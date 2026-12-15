# N150 시험 캐시 정리

루트 파일시스템이 80% 이상 차면 하루 두 번 한국 시각 04시 32분과 16시 32분부터 최대 5분의 무작위 지연을 두고 검사한다. 전원이 꺼져 놓친 회차는 부팅 뒤 처리한다. 운영 경고와 배포 전 점검 기준은 그대로 둔다.

## 적용 범위

- 로컬 Docker 기본 빌더가 240시간 이상 사용하지 않은 일반 캐시 중 회수 가능하고 공유되지 않은 불변 항목을 회차당 최대 16개 선택한다. 조회 결과에서 다른 항목이 참조하는 부모는 다음 검사로 미룬다. 실행 직전 같은 ID와 기간·종류 조건을 다시 검사한다. 다른 빌더, 운영 이미지와 복구 태그는 건드리지 않는다.
- 일회성 Pinvi 시험 시에만 `PINVI_PLAYWRIGHT_RUNNER_VOLUME_PREFIX=pinvi-pw-<실행명>`을 쓴다. 실행명은 영문 소문자나 숫자로 시작하는 최대 40자의 소문자·숫자·하이픈이다. 이 접두사는 폐기 가능한 시험 캐시 전용이다. 영구 데이터에는 사용하지 않는다.
- 생성 후 14일이 지났고 트리 전체의 내용·메타데이터가 14일 넘게 바뀌지 않은 미연결 로컬 볼륨을 회차당 최대 2개 처리한다. 옵션·라벨이 있거나 컨테이너 연결, 겹치는 바인드 마운트, 호스트의 열린 파일 또는 작업 경로가 확인되면 보존한다. 지정한 node-exporter의 읽기 전용 루트 관측만 허용한다.
- `-npm-cache`는 캐시 서명과 허용한 디렉터리·파일 경로가 일치해야 한다. 해당 볼륨의 npm 디버그 로그도 함께 정리된다. 압축을 푼 Node 런타임까지 들어간 세대는 자동 삭제 대상에서 제외한다. `-node-modules`는 설치 키·잠금 파일·실행 디렉터리와 다른 보존본의 전체 해시가 일치해야 한다. 보존본은 이름 순으로 앞서야 한다. 해시 계산 뒤 양쪽 파일의 식별자와 변경 시각도 대조한다.
- 기본 Playwright 볼륨, 다른 접두사, 작업 디렉터리, 백업, DB, 이미지와 운영 로그는 이 정책의 범위 밖이다. 보존 대상이 늘어나면 용량이 계속 증가할 수 있다. 기존 디스크 경고가 발생하면 점유 원인을 별도로 조사한다.

Manager 변경 잠금이 이미 잡혔거나 Dagster 실행이 대기·진행 중이면 건너뛴다. 최근 60초 전체 입출력 대기율이 15% 이상이거나 판독할 수 없을 때도 건너뛴다. Docker나 Dagster 조회 오류는 실행 실패로 남긴다. Docker의 볼륨 삭제는 강제 옵션을 사용하지 않는다. 수동으로 볼륨 경로에 쓰거나 볼륨을 재생성하는 작업은 타이머를 멈추고 서비스 종료를 확인한 뒤 진행한다.

## 설치와 검증

N150에서만 사용한다. Manager 가상환경과 로컬 Docker 기본 컨텍스트가 필요하다. 신뢰할 수 있는 배포본에서 아래 세 파일의 해시를 확인한다. 호스트 식별 파일은 로컬에서만 생성하고 다른 장비로 복사하지 않는다.

```bash
for dir in /etc/kor-travel-docker-manager /usr/local/libexec
do
  if [ ! -d "$dir" ]; then sudo install -d -m 0755 "$dir"; fi
done
sudo install -m 0600 /etc/machine-id /etc/kor-travel-docker-manager/cache-retention.machine-id
sudo install -m 0644 scripts/n150_cache_retention.py /usr/local/libexec/ktdm-n150-cache-retention.py
sudo install -m 0644 deploy/systemd/ktdm-n150-cache-retention.{service,timer} /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/ktdm-n150-cache-retention.{service,timer}
sudo systemctl daemon-reload
sudo /opt/kor-travel-docker-manager/backend/.venv/bin/python -IB /usr/local/libexec/ktdm-n150-cache-retention.py
```

마지막 명령은 미리보기다. 후보 수와 여유 공간을 점검한 후 최초 한 번 실행한다. 로그의 빌드 요청 건수와 실제 회수 건수는 다를 수 있다. 실행 전후 기본 빌더의 캐시, 컨테이너 상태, 이미지와 보호 대상 볼륨 목록을 비교한 후 예약을 켠다.

```bash
sudo systemctl start ktdm-n150-cache-retention.service
sudo journalctl -u ktdm-n150-cache-retention.service -n 12 --no-pager
sudo systemctl enable --now ktdm-n150-cache-retention.timer
systemctl list-timers ktdm-n150-cache-retention.timer
```

예약을 해제하려면 `sudo systemctl disable --now ktdm-n150-cache-retention.timer`를 실행한다. 이미 실행 중인 서비스가 끝났는지 확인한다. 삭제된 캐시는 다음 사용 시 재생성된다. 앱과 DB를 재설치할 필요는 없다.
