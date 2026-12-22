#!/usr/bin/env sh
# issue #148/#177: PostgreSQL database별 standalone 백업 wrapper. concierge·pinvi·transport·
# dagster_shared는 공용 instance(kor-travel-shared-postgres)에 있다. 옛 프로젝트별 Dagster metadata DB
# (geo_dagster·transport_dagster)는 platform-topology.md §7 4단계로 막히고 DROP되므로 대상에서 뺐다 —
# 호스트 crontab의 그 두 줄도 함께 지운다(남기면 매일 exit 2로 끝난다).
# geo application DB role은 kor-travel-geo 앱 레벨 스케줄 백업이 정본이므로
# cron/systemd timer에 넣지 않는다.
# cron/systemd timer에서는 H49가 승인한 role 가운데 남은 둘(concierge·pinvi)과, 2026-09-28 오너 결정으로
# transport 저장소의 자체 cron을 대신하는 transport, 그리고 공용 Dagster instance의 metadata DB
# `dagster_shared`(platform-topology.md §7 — stage 4의 전제가 이 백업 7일 연속 초록이다)만 부른다. Map application과
# geo application은 각각 #148 정책·geo 앱 백업과 중복되므로 이 wrapper의 주기 대상이 아니다.
# transport application DB(약 13 GB, dump 약 1 GB·약 9분)는 3일마다 02:15 KST(17:15 UTC)에
# 뜬다 — transport 자신의 Dagster job(매시 :00, 03:00·03:30 KST reference, ferry :45)을 피한 자리다.
# 디스크 여유는 ktdctl이 role마다 시작 전에 확인하고, 모자라면 시작하지 않고 exit 2다.
# 아래 `>>` append 로그의 로테이션은 trusted installer가 .env의 KTDM_BACKUP_ROOT로
# /etc/logrotate.d/kor-travel-docker-manager를 렌더링해 설치한다(GM-03). 로테이션을
# 원하면 KTDM_BACKUP_ROOT를 **crontab 라인뿐 아니라 .env에도** 선언해야 한다 —
# installer는 .env만 읽는다. **.env에 그 키가 없으면 로테이션이 없고**(installer가 경고 한
# 줄만 남긴다), backend(UI)도 cron과 다른 root(backend 계정의 `~/backups`)를 읽어 신선도
# 배지가 cron dump를 보지 못한다 — 2026-09-28 n150이 그 상태다(docs/docker-management.md
# "PostgreSQL 백업" 참고). 공유 백업 디렉터리(chgrp+2770)를 쓰면 KTDM_BACKUP_SHARED_GROUP을
# **두 곳에** 선언한다: .env(backend, 그리고 logrotate가 group-writable 부모를 거부하지 않게)와
# 이 crontab(CRON_TZ=UTC 아래 환경 줄 `KTDM_BACKUP_SHARED_GROUP=<group>` — ktdctl이 .env에서 읽는
# 값은 `KTDM_HOST` 하나뿐이다). backend와 cron이 다른 계정으로 같은 root를 쓰면(n150) 공유 그룹 없이는 UI 생성이
# 409로 거절된다(cron의 role 디렉터리를 망가뜨리지 않게). UI로도 만들 때만 공유 그룹을 한다.
# crontab이 가리키는 체크아웃은 설치본(/opt)과 별개다 — 설치 뒤 backend/src·
# config/docker-targets.yml·이 파일을 함께 맞춘다(docs/docker-management.md "PostgreSQL 백업").
# 다음 줄을 crontab에 한 번 넣어 host timezone과 무관하게 UTC로 고정한다:
#   CRON_TZ=UTC
#   30 3 * * * KTDM_BACKUP_ROOT=/absolute/backup/root /absolute/path/to/kor-travel-docker-manager/scripts/run-standalone-backup.sh concierge 7 >>/absolute/backup/root/concierge.log 2>&1
#   55 3 * * * KTDM_BACKUP_ROOT=/absolute/backup/root /absolute/path/to/kor-travel-docker-manager/scripts/run-standalone-backup.sh pinvi 7 >>/absolute/backup/root/pinvi.log 2>&1
#   15 17 */3 * * KTDM_BACKUP_ROOT=/absolute/backup/root /absolute/path/to/kor-travel-docker-manager/scripts/run-standalone-backup.sh transport 3 >>/absolute/backup/root/transport.log 2>&1
# `dagster_shared`는 **설치본 경로**로 건다 — 위 줄들이 가리키는 옛 사본(n150의
# /home/digitie/kor-travel-docker-manager, git이 아니다)의 허용 목록에는 이 role이 없어 exit 2로
# 조용히 끝난다. 설치본은 trusted install이 매번 git에서 다시 쓰므로 따로 맞출 것이 없다(설치본의
# ktdctl은 비-root cron 계정으로 돈다 — 2026-09-30 n150 `db-backup list` 실측):
# n150에서는 01:32 KST(16:32 UTC)로 예약한다. 예전 12:40 KST에는 공용 PG의
# 메타데이터 dump와 Map 공간 조회가 같은 디스크에서 겹쳐 조회 503이 발생했다.
#   32 16 * * * KTDM_BACKUP_ROOT=/absolute/backup/root /opt/kor-travel-docker-manager/scripts/run-standalone-backup.sh dagster_shared 7 >>/absolute/backup/root/dagster_shared.log 2>&1
# forest(n150)는 작은 DB라 매일 뜬다. dagster_shared와 같은 이유로 설치본 경로로 건다:
#   5 4 * * * KTDM_BACKUP_ROOT=/absolute/backup/root /opt/kor-travel-docker-manager/scripts/run-standalone-backup.sh forest 7 >>/absolute/backup/root/forest.log 2>&1
# `ui_password`는 켠 앱이 있는 호스트(n150·odroid)마다 매일 건다. 옛 사본을 되살리면 그때의 비밀번호가 살아난다:
#   20 3 * * * KTDM_BACKUP_ROOT=/absolute/backup/root /opt/kor-travel-docker-manager/scripts/run-standalone-backup.sh ui_password 14 >>/absolute/backup/root/ui_password.log 2>&1
# **`KTDM_HOST`(#477, ADR-58).** 운영 설치본의 ktdctl은 자기 호스트를 프로세스 env `KTDM_HOST` →
# root `.env`의 `KTDM_HOST` 순으로 정한다. root `.env`는 root:root 0600이라 **비-root cron 계정은 그
# 파일을 읽지 못한다** — 그래서 호스트마다 crontab의 CRON_TZ 아래 환경 줄로 `KTDM_HOST=<host>`를 넣는다
# (`docs/prod-deployment.md` "주기 백업 cron과 KTDM_HOST"). 빠지면 아래에서 바로 exit 2로 끝난다.
#   KTDM_HOST=n150
# 2단계 검증은 이 줄의 명령을 **cron 계정으로, 같은 경로·같은 env로** 한 번 손으로 돌리는 것이다 —
# 다른 경로의 wrapper로 검증하면 cron이 실제로 부르는 트리를 보지 않은 것이다.
set -eu

ROLE="${1:?usage: run-standalone-backup.sh <role> <keep>}"
KEEP="${2:?usage: run-standalone-backup.sh <role> <keep>}"
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PROJECT_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
KTDCTL="${KTDCTL:-$PROJECT_ROOT/backend/.venv/bin/ktdctl}"

case "$ROLE" in
  concierge|pinvi|transport|dagster_shared|forest|ui_password) ;;
  *)
    printf 'periodic standalone backup is not enabled for role: %s\n' "$ROLE" >&2
    exit 2
    ;;
esac

BACKUP_ROOT="${KTDM_BACKUP_ROOT:?KTDM_BACKUP_ROOT must be set to an absolute path}"
case "$BACKUP_ROOT" in
  /*) ;;
  *)
    printf 'KTDM_BACKUP_ROOT must be absolute\n' >&2
    exit 2
    ;;
esac

if [ ! -x "$KTDCTL" ] && [ -x "$PROJECT_ROOT/backend/ktd_venv/bin/ktdctl" ]; then
  KTDCTL="$PROJECT_ROOT/backend/ktd_venv/bin/ktdctl"
fi
[ -x "$KTDCTL" ] || {
  printf 'ktdctl is not executable: %s\n' "$KTDCTL" >&2
  exit 2
}

# 운영 설치본(`.ktdm-source-revision`)에서 `KTDM_HOST`가 env에 없고 root `.env`를 이 계정이 읽을 수
# 없으면 ktdctl을 부르기 전에 끝낸다 — ktdctl도 같은 사유로 거부하지만, 여기서 멈추면 cron 로그에
# 고칠 자리(crontab 환경 줄)가 바로 남는다. `.env`의 내용은 읽지도 싣지도 않는다.
if [ -z "${KTDM_HOST:-}" ] && [ -e "$PROJECT_ROOT/.ktdm-source-revision" ] \
  && [ -e "$PROJECT_ROOT/.env" ] && [ ! -r "$PROJECT_ROOT/.env" ]; then
  printf 'Manager root .env is unreadable by this user (%s); set KTDM_HOST in the process environment (crontab line KTDM_HOST=<host>)\n' "$PROJECT_ROOT/.env" >&2
  exit 2
fi

log() {
  printf '[%s] [standalone-backup:%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$ROLE" "$*"
}

# 관리 화면 비밀번호 저장소(docs/ui-password.md)는 PostgreSQL이 아니라 작은 SQLite 파일이다. 이 호스트에서 켠 앱을 모두 뜬다.
if [ "$ROLE" = ui_password ]; then
  log "creating backup (keep=$KEEP)"
  "$KTDCTL" ui-password backup --keep "$KEEP"
  log "done"
  exit 0
fi

log "creating backup"
"$KTDCTL" db-backup create "$ROLE"
log "gc (keep=$KEEP)"
"$KTDCTL" db-backup gc "$ROLE" --keep "$KEEP"
log "done"
