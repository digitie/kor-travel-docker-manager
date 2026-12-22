"""현재 서비스 release의 명시 등록·조회 CLI. 앱을 빌드하거나 교체하지 않는다."""
from __future__ import annotations

import argparse
import json
import os
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import docker

from kor_travel_docker_manager.services.c6c_deployment import (
    DeploymentContractError,
    manager_mutation_lock,
)
from kor_travel_docker_manager.services.registry import (
    current_host,
    load_targets_config,
    target_hosts,
)
from kor_travel_docker_manager.services.service_release import (
    ServiceReleaseError,
    adopt_release,
    read_current_release,
    verify_release,
)

DEFAULT_RELEASE_ROOT = Path('/srv/ktdm-releases')


def _declaration(service: str, config: dict[str, Any]) -> dict[str, Any]:
    declarations = config.get('service_releases', {})
    if service not in declarations or service not in config['targets']:
        raise ServiceReleaseError('등록되지 않은 서비스 release입니다')
    declaration = declarations[service]
    if not isinstance(declaration, dict) or set(declaration) != {'groups'}:
        raise ServiceReleaseError('release catalog 형태가 올바르지 않습니다')
    if current_host(config) not in target_hosts(service, config):
        raise ServiceReleaseError('현재 호스트가 이 release의 소유 호스트와 다릅니다')
    groups = declaration['groups']
    if not isinstance(groups, dict) or not groups:
        raise ServiceReleaseError('release Compose 그룹이 필요합니다')
    declaration = deepcopy(declaration)
    groups = declaration['groups']
    for group in groups.values():
        if isinstance(group, dict) and group.get('external_project') is True:
            external = config['targets'][service].get('external_project')
            if not isinstance(external, dict) or not {'project', 'working_dir'} <= set(external):
                raise ServiceReleaseError('정본 external project 좌표가 없습니다')
            group.pop('external_project')
            if 'project' in group or 'working_dir' in group:
                raise ServiceReleaseError('external project 좌표를 중복 선언할 수 없습니다')
            group['project'] = external['project']
            group['working_dir'] = external['working_dir']
    roles: set[str] = set()
    fields = {'project', 'working_dir', 'config_files', 'env_file', 'runtime_services', 'oneshot_services'}
    for group in groups.values():
        if not isinstance(group, dict) or set(group) != fields:
            raise ServiceReleaseError('release Compose 그룹 선언이 올바르지 않습니다')
        runtime, oneshot = group['runtime_services'], group['oneshot_services']
        if not isinstance(runtime, list) or not isinstance(oneshot, list) or not (runtime or oneshot):
            raise ServiceReleaseError('release 서비스 역할이 필요합니다')
        names = runtime + oneshot
        if any(not isinstance(name, str) or not name for name in names):
            raise ServiceReleaseError('release 서비스 이름이 올바르지 않습니다')
        if len(set(names)) != len(names) or roles.intersection(names):
            raise ServiceReleaseError('release 서비스 역할이 중복되었습니다')
        roles.update(names)
    return declaration


def _profile(service: str, declaration: dict[str, Any], entries: list[str]) -> dict[str, Any]:
    explicit: dict[str, str] = {}
    for entry in entries:
        name, separator, value = entry.partition('=')
        if separator != '=' or name in explicit:
            raise ServiceReleaseError('one-shot 이미지 지정이 없거나 중복되었습니다')
        explicit[name] = value
    expected = {name for group in declaration['groups'].values() for name in group['oneshot_services']}
    if set(explicit) != expected:
        raise ServiceReleaseError('catalog의 모든 one-shot 이미지 ID를 빠짐없이 명시해야 합니다')
    groups = {}
    for key, group in declaration['groups'].items():
        groups[key] = deepcopy(group)
        groups[key].pop('oneshot_services')
        groups[key]['oneshot_images'] = {name: explicit[name] for name in group['oneshot_services']}
    return {'service': service, 'groups': groups}


def _check_roles(manifest: dict[str, Any], declaration: dict[str, Any]) -> None:
    # 최초 core 배포 전의 실제 ui-only CURRENT는 그대로 읽는다. 새 역할을 발행하지 않는다.
    if (manifest.get('service') == 'pinvi' and set(manifest['groups']) == {'ui'}
            and set(declaration['groups']) == {'ui', 'core'}):
        core_group, ui_group = declaration['groups']['core'], declaration['groups']['ui']
        if (set(core_group['runtime_services']) != {'pinvi-api', 'pinvi-dagster-code-server'}
                or core_group['oneshot_services'] or ui_group['runtime_services'] != ['pinvi-web']
                or any(core_group[k] != ui_group[k] for k in
                       ('project', 'working_dir', 'config_files', 'env_file'))):
            raise ServiceReleaseError('Pinvi 최초 core catalog의 역할·좌표가 다릅니다')
        declaration = {**declaration, 'groups': {'ui': ui_group}}
    if set(manifest['groups']) != set(declaration['groups']):
        raise ServiceReleaseError('현재 release와 catalog의 Compose 그룹이 다릅니다')
    for key, group in declaration['groups'].items():
        actual = manifest['groups'][key]
        if (set(actual['runtime_services']) != set(group['runtime_services'])
                or set(actual['oneshot_images']) != set(group['oneshot_services'])
                or actual['project'] != group['project']
                or actual['working_dir'] != group['working_dir']):
            raise ServiceReleaseError('현재 release와 catalog의 역할·좌표가 다릅니다')
        base = Path(group['working_dir'])
        files = [str(Path(f) if Path(f).is_absolute() else base / f) for f in group['config_files']]
        env = group['env_file']
        env = str(Path(env) if Path(env).is_absolute() else base / env) if env is not None else None
        if actual['config_files'] != files or actual['env_file'] != env:
            raise ServiceReleaseError('현재 release와 catalog의 Compose 파일이 다릅니다')


def _compose_plan(service: str, group_name: str, *, root: Path, config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """고정 pointer를 한 번씩 읽어 같은 project의 모든 overlay 인자를 만든다."""
    declaration = _declaration(service, config)
    if group_name not in declaration['groups']:
        raise ServiceReleaseError('등록되지 않은 Compose 그룹입니다')
    own = read_current_release(service, root=root)
    _check_roles(own, declaration)
    selected = own['groups'][group_name]
    project = selected['project']
    argv = ['docker', 'compose', '--project-name', project,
            '--project-directory', selected['working_dir']]
    if selected['env_file'] is not None:
        argv += ['--env-file', selected['env_file']]
    for compose_file in selected['config_files']:
        argv += ['-f', compose_file]
    owners: dict[str, str] = {}
    overlays = []
    manifests = {service: own}
    for sibling in sorted(config.get('service_releases', {})):
        if current_host(config) not in target_hosts(sibling, config):
            continue
        sibling_declaration = _declaration(sibling, config)
        matching = [group for group in sibling_declaration['groups'].values() if group['project'] == project]
        if not matching:
            continue
        if any(group['working_dir'] != selected['working_dir'] for group in matching):
            raise ServiceReleaseError('같은 Compose project의 working_dir가 다릅니다')
        manifest = manifests.get(sibling)
        if manifest is None:
            manifest = read_current_release(sibling, root=root)
            _check_roles(manifest, sibling_declaration)
            manifests[sibling] = manifest
        for group in manifest['groups'].values():
            if group['project'] != project:
                raise ServiceReleaseError('한 release의 서로 다른 project overlay는 분리 등록이 필요합니다')
            for name in group['runtime_services'] + list(group['oneshot_images']):
                if name in owners:
                    raise ServiceReleaseError('같은 Compose 서비스의 release 소유자가 중복되었습니다')
                owners[name] = sibling
        overlay = str(Path(manifest['release_directory']) / 'images.yml')
        overlays.append(overlay)
        argv += ['-f', overlay]
    return ({'service': service, 'group': group_name, 'project': project,
             'argv': argv, 'runtime_services': selected['runtime_services'], 'overlays': overlays}, manifests)


def compose_arguments(service: str, group_name: str, *, root: Path, config: dict[str, Any]) -> dict[str, Any]:
    """기존 공개 argv 출력은 유지하고 실행 경로는 같은 고정 manifest를 공유한다."""
    return _compose_plan(service, group_name, root=root, config=config)[0]


def _wait_seconds(value: str) -> int:
    seconds = int(value)
    if not 1 <= seconds <= 600:
        raise argparse.ArgumentTypeError('health 대기는 1~600초여야 합니다')
    return seconds


def _recreate(service: str, group: str, *, only: str | None, root: Path, config: dict[str, Any], execute: bool,
              wait_timeout: int = 120) -> dict[str, Any]:
    from kor_travel_docker_manager.services.service_release_compose import recreate_current

    if os.geteuid() != 0:
        raise ServiceReleaseError('release 구성 확인·재생성은 root로 실행해야 합니다')
    with manager_mutation_lock():
        plan, manifests = _compose_plan(service, group, root=root, config=config)
        if service == 'transport':
            from kor_travel_docker_manager.services.transport_runtime import local_client
            client = local_client()
        else:
            client = docker.from_env(timeout=10)
        try:
            return recreate_current(plan, manifests, client=client, execute=execute, wait_timeout=wait_timeout, only=only)
        finally:
            client.close()


def assert_recreatable(service: str, runtime_service: str, *, root: Path = DEFAULT_RELEASE_ROOT) -> None:
    """`resolve`와 같은 검사. release로 관리하지 않는 서비스(Concierge)는 재생성 명령이 스스로 확인하므로 지나간다."""

    config = load_targets_config()
    groups = (config.get('service_releases') or {}).get(service, {}).get('groups', {})
    group = next((name for name, item in groups.items() if runtime_service in item['runtime_services']), None)
    if group is None:
        return
    try:
        payload = _recreate(service, group, only=runtime_service, root=root, config=config, execute=False)
        reason = '' if payload.get('success') else payload.get('stderr') or payload.get('error_type') or '구성을 해석하지 못했습니다'
    except (ServiceReleaseError, DeploymentContractError) as exc:
        reason = str(exc)
    except docker.errors.DockerException as exc:
        reason = f'Docker 조회에 실패했습니다({type(exc).__name__})'
    if reason:
        raise ServiceReleaseError(f'지금은 {runtime_service}를 다시 만들 수 없어 아무것도 바꾸지 않았습니다. 먼저 '
                                  f'service-release resolve {service} --group {group}이 통과해야 합니다: {reason}')


def _require_ui_password_gated(service: str, config: dict[str, Any], *, gated: bool) -> None:
    """비밀번호 저장소를 켠 앱은 관문을 부르는 배포만 통과시킨다.

    앱 저장소의 배포 스크립트는 파일을 바꾸기 전에 `verify`를 부른다. 관문이 생기기 전 커밋의 스크립트도 그렇다. 그 커밋의 compose에는
    저장소 경로가 없어, 배포되면 처음 비밀번호가 다시 통한다. Manager가 직접 만드는 앱은 재생성 경로가 스스로 관문을 지난다.
    켠 기록이 사라졌어도 배포 env 파일에 경로가 있으면 켠 것으로 본다.
    """
    from kor_travel_docker_manager.services import ui_password_rotation as rotation
    from kor_travel_docker_manager.services import ui_password_store

    app = rotation.BY_APP.get(service)
    groups = config['service_releases'][service]['groups'].values()
    if gated or app is None or not any(group.get('external_project') for group in groups):
        return
    try:
        enabled = rotation.enabled_record(app) is not None or ui_password_store.path_declared(app, config)
    except (OSError, ValueError) as exc:
        raise ServiceReleaseError(f'비밀번호 저장소를 켠 기록이나 배포 env 파일을 읽지 못했습니다({type(exc).__name__})') from exc
    if enabled:
        raise ServiceReleaseError(
            f'{app.title}은 비밀번호 저장소를 켰습니다. ui-password gate를 부르지 않는 이전 배포 스크립트는 쓸 수 없습니다. '
            '관문이 있는 커밋으로 배포하십시오. 손으로 확인할 때는 --ui-password-gated를 붙입니다(docs/ui-password.md §1)')


def _run(args: argparse.Namespace) -> int:
    if args.release_action in {'adopt', 'recreate'} and not args.confirm:
        print(json.dumps({'success': False, 'message': '변경하려면 --confirm이 필요합니다'}, ensure_ascii=False))
        return 2
    try:
        config = load_targets_config()
        declaration = _declaration(args.service, config)
        root = Path(args.root)
        if args.release_action == 'configure-transport':
            from kor_travel_docker_manager.services.transport_runtime import configure
            payload = configure(args, config)
        elif args.release_action == 'apply-core-candidate':
            metrics_fd = getattr(args, 'enable_transport_metrics', None)
            if metrics_fd is not None and args.service != 'transport':
                raise ServiceReleaseError('--enable-transport-metrics는 transport core 전용입니다')
            from kor_travel_docker_manager.services.core_candidate_profile import PROFILES
            if args.skip_post_deploy_warm and args.service not in PROFILES:
                raise ServiceReleaseError('--skip-post-deploy-warm은 transport·forest에만 쓸 수 있습니다')
            from kor_travel_docker_manager.services.service_release_core_candidate import (
                apply_transport_core_candidate,
            )

            apply_core = apply_transport_core_candidate
            if args.service == 'weather':
                from kor_travel_docker_manager.services.service_release_weather_candidate import (
                    apply_weather_core_candidate,
                )
                apply_core = apply_weather_core_candidate
            elif args.service == 'geo':
                from kor_travel_docker_manager.services.service_release_geo_candidate import (
                    apply_geo_core_candidate,
                )
                apply_core = apply_geo_core_candidate
            elif args.service == 'pinvi':
                from kor_travel_docker_manager.services.service_release_pinvi_candidate import (
                    apply_pinvi_core_candidate,
                )
                apply_core = apply_pinvi_core_candidate
            payload = apply_core(
                args.service, root=root, config=config, source_sha=args.source_sha,
                source_clone=Path(args.source_clone), receipt_path=Path(args.receipt),
                receipt_sha256=args.sha256, build_receipt_path=Path(args.build_receipt),
                build_receipt_sha256=args.build_sha256, execute=args.confirm,
                **({'metrics_approval_fd': metrics_fd} if metrics_fd is not None else {}),
            )
            if args.service in PROFILES and args.confirm and payload.get('success') is True:
                # G·project lease를 푼 뒤의 best-effort warm이다. 결과는 기록만 하고 exit code·current를 바꾸지 않는다.
                if args.skip_post_deploy_warm:
                    payload['post_deploy_warm'] = {'status': 'skipped', 'reason': 'operator'}
                else:
                    print(f'post-deploy-warm: {PROFILES[args.service].title} core published; running best-effort warm '
                          '(<=600s; it never changes the deploy result, Ctrl-C stops only the warm)',
                          file=sys.stderr, flush=True)
                    try:
                        from kor_travel_docker_manager.services.service_release_core_candidate import (
                            post_deploy_warm,
                        )
                        warm = post_deploy_warm(
                            source_clone=Path(args.source_clone), source_sha=args.source_sha,
                            root=root, config=config, service=args.service,
                        )
                    except BaseException as exc:  # noqa: BLE001 - 발행된 배포 결과를 잃지 않는다.
                        warm = {'status': 'error', 'error_type': type(exc).__name__, 'clean': False}
                    if metrics_fd is not None:
                        warm = {key: warm[key] for key in ('status', 'clean', 'warning_count') if key in warm}
                    payload['post_deploy_warm'] = warm
                    for line in warm.get('warnings', []):
                        print(line, file=sys.stderr)
                    print(f"post-deploy-warm: {warm.get('status')} clean={warm.get('clean')} "
                          f"warnings={warm.get('warning_count', 0)}", file=sys.stderr, flush=True)
        elif args.release_action == 'apply-candidate':
            from kor_travel_docker_manager.services.service_release_candidate import (
                apply_ui_candidate,
            )

            payload = apply_ui_candidate(
                args.service, group=args.group, root=root, config=config, image_id=args.image_id,
                source_sha=args.source_sha, source_clone=Path(args.source_clone),
                wait_timeout=args.wait_timeout, execute=args.confirm,
            )
        elif args.release_action == 'apply-component-ui':
            from kor_travel_docker_manager.services.service_release_component_candidate import (
                apply_component_ui_candidate,
            )

            payload = apply_component_ui_candidate(
                args.service, root=root, config=config, image_id=args.image_id,
                source_sha=args.source_sha, source_clone=Path(args.source_clone),
                wait_timeout=args.wait_timeout, execute=args.confirm, component=args.component,
            )
        elif args.release_action == 'compose-args':
            payload = compose_arguments(args.service, args.group, root=root, config=config)
        elif args.release_action in {'resolve', 'recreate'}:
            payload = _recreate(args.service, args.group, only=args.only, root=root, config=config,
                                execute=args.release_action == 'recreate', wait_timeout=getattr(args, 'wait_timeout', 120))
        elif args.release_action == 'adopt':
            if os.geteuid() != 0:
                raise ServiceReleaseError('release 등록은 root로 실행해야 합니다')
            profile = _profile(args.service, declaration, args.oneshot_image)
            # 생성자의 Docker 조회도 기존 G를 획득한 뒤 수행한다. 내부 G는 기존 재진입 계약을 쓴다.
            with manager_mutation_lock():
                client = docker.from_env(timeout=10)
                try:
                    payload = adopt_release(profile, root=root, client=client,
                                            replace_current=args.replace_current)
                finally:
                    client.close()
        else:
            if args.release_action == 'verify':
                _require_ui_password_gated(args.service, config, gated=args.ui_password_gated)
            manifest = read_current_release(args.service, root=root)
            _check_roles(manifest, declaration)
            if args.release_action == 'show':
                payload = manifest
            else:
                client = docker.from_env(timeout=10)
                try:
                    payload = verify_release(args.service, root=root, client=client)
                finally:
                    client.close()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if payload.get('result') == 'drift' or payload.get('success') is False else 0
    except (ServiceReleaseError, DeploymentContractError) as exc:
        print(json.dumps({'success': False, 'message': str(exc)}, ensure_ascii=False))
        return 2
    except docker.errors.DockerException as exc:
        print(json.dumps({'success': False, 'message': 'Docker 조회에 실패했습니다',
                          'error_type': type(exc).__name__}, ensure_ascii=False))
        return 2


class _MetricsApproval(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if (getattr(namespace, self.dest, None) is not None or not values.isascii()
                or not values.isdecimal() or len(values) > 9 or int(values) < 3):
            parser.error("Transport 계측 승인 FD는 한 번만 지정해야 합니다")
        setattr(namespace, self.dest, int(values))


def add_service_release_parser(subparsers: Any) -> None:
    parser = subparsers.add_parser('service-release', help='현재 서비스 이미지의 등록·조회·차이를 확인합니다.')
    actions = parser.add_subparsers(dest='release_action', required=True)
    for action in ('show', 'verify', 'adopt', 'compose-args', 'resolve', 'recreate', 'apply-candidate', 'apply-component-ui', 'apply-core-candidate', 'configure-transport'):
        child = actions.add_parser(action)
        child.add_argument('service')
        child.add_argument('--root', default=str(DEFAULT_RELEASE_ROOT))
        child.add_argument('--json', action='store_true', help='JSON 출력(기본값)')
        if action == 'verify':
            child.add_argument('--ui-password-gated', action='store_true',
                               help='컨테이너를 바꾸기 전에 ui-password gate를 부르는 배포임을 밝힙니다. 저장소를 켠 앱에 필요합니다.')
        if action == 'adopt':
            child.add_argument('--confirm', action='store_true')
            child.add_argument('--replace-current', action='store_true', help='현재 실행 이미지를 명시 재등록합니다.')
            child.add_argument('--oneshot-image', action='append', default=[], metavar='SERVICE=sha256:ID')
        if action in {'compose-args', 'resolve', 'recreate'}:
            child.add_argument('--group', default='main')
        if action in {'resolve', 'recreate'}:
            child.add_argument('--only', metavar='SERVICE', help='묶음의 서비스 하나만 다시 만듭니다. 그 서비스는 멈춰 있어도 되고 나머지는 그대로 둡니다.')
        if action == 'configure-transport':
            child.allow_abbrev = False
            child.add_argument('--mode', required=True, choices=(
                'enable-valkey', 'disable-valkey', 'gateway', 'rollback-gateway'))
            child.add_argument('--source-sha', required=True)
            child.add_argument('--source-clone', required=True)
            child.add_argument('--cid', required=True)
            child.add_argument('--previous-sha')
            child.add_argument('--valkey-file')
            choice = child.add_mutually_exclusive_group(required=True)
            choice.add_argument('--dry-run', action='store_true')
            choice.add_argument('--confirm', metavar='SHA256')
        if action == 'apply-core-candidate':
            child.allow_abbrev = False
            child.add_argument('--enable-transport-metrics', action=_MetricsApproval, metavar='FD',
                               help='Transport 최초 계측 전환에만 봉인된 승인 FD를 전달합니다.')
            child.add_argument('--source-sha', required=True)
            child.add_argument('--source-clone', required=True)
            child.add_argument('--build-receipt', required=True)
            child.add_argument('--build-sha256', required=True)
            child.add_argument('--receipt', required=True)
            child.add_argument('--sha256', required=True)
            child.add_argument('--skip-post-deploy-warm', action='store_true',
                               help='transport·forest 성공 적용 뒤 자동 warm(scripts/post-deploy-warm.sh)을 건너뜁니다.')
            approval = child.add_mutually_exclusive_group(required=True)
            approval.add_argument('--confirm', action='store_true')
            approval.add_argument('--dry-run', action='store_true')
        if action == 'apply-candidate':
            child.add_argument('--group', default='ui')
            child.add_argument('--image-id', required=True)
            child.add_argument('--source-sha', required=True)
            child.add_argument('--source-clone', required=True)
            approval = child.add_mutually_exclusive_group(required=True)
            approval.add_argument('--confirm', action='store_true')
            approval.add_argument('--dry-run', action='store_true')
            child.add_argument('--wait-timeout', type=_wait_seconds, default=120, metavar='SECONDS')
        if action == 'apply-component-ui':
            child.add_argument('--component', help='target에 등록된 추가 UI 선택 이름')
            child.add_argument('--image-id', required=True)
            child.add_argument('--source-sha', required=True)
            child.add_argument('--source-clone', required=True)
            approval = child.add_mutually_exclusive_group(required=True)
            approval.add_argument('--confirm', action='store_true')
            approval.add_argument('--dry-run', action='store_true')
            child.add_argument('--wait-timeout', type=_wait_seconds, default=120, metavar='SECONDS')
        if action == 'recreate':
            child.add_argument('--confirm', action='store_true')
            child.add_argument('--wait-timeout', type=_wait_seconds, default=120, metavar='SECONDS')
        child.set_defaults(func=_run)
