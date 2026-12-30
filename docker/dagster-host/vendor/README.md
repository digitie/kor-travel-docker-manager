# Common Python py-v1.19.1 발행 전 제작본

- Common dc906a64f1c22832e2639c882a563a2e117faf6c, 패키지 트리 152af0bf9bfaf179e6526f55018372544aa531d3
- wheel SHA-256 5c4aaf78dd34809b8181467dd2afa1485c8ca47fc485d73495bbc3bb84a7e23a, sdist SHA-256 983a67f71849f955cee30742796ba96c3c30db01ffd9324b2637091f637666cc
- Git 원문과 sdist, 패키지 파일 216개와 RECORD 해시 222개를 대조했다. 호스트 입력 태그 6334b30e7c60efd1.
- 1.12.0의 초기화 모듈, daemon_pool, dagster_webserver, 두 SQLAlchemy 플러그인과 실행 진입점이 같다. 사본과의 차이는 없다.
- 배포 및 원복 조건은 [호스트 교체 절차](../../../docs/dagster-host-upgrade.md)에 있다.

## 이전 기록

# Common Python py-v1.12.0

- Common 921bb02bf8ca8affde867f4aa4f0e4ead1f6c512, 패키지 트리 c7a74be236be8c7ee91ebd6186e8c930cbaadb4a
- wheel SHA-256 1054f8533cf92db56b059a6d3b130c799be6ee49ef2dcbdeb8bb1eec66fd883a, sdist SHA-256 4a557b4e280b9fdc6dc75dc187e0ff93f2beb2c5845424fbcc08e8c87a0706e5
- 패키지 파일 211개를 태그의 Git 원문과 대조했다. RECORD 해시 217개, 호스트 입력 태그 ec7527b8e90e8b12.
- 이 이미지가 쓰는 `daemon_pool`, `dagster_webserver`, 두 SQLAlchemy plugin은 1.11.0과 같다. backend 사본의 판은 `kor-travel-common.vendored.json`에 있다.

# Common Python py-v1.11.0

- Common 38e00854b93ba5364a1252a1c17eb8f506c4094c, 패키지 트리 79437fa94711fd627d2eb214e5d63e8f1682261b
- wheel SHA-256 1a85232f7da74b9178628a5caeb6a2efeef87eb66682b4e63ebab304361254bd, sdist SHA-256 26a520e2fc70315b80cfff7bfcc08600f8ea4b2f125b6ac5594014575633dbef
- 패키지 파일 182개, RECORD 해시 188개, 호스트 입력 태그 97579da91d9b2d3d.

## 이전 기록

# Common Python py-v1.10.0

- Common dae61aeb842829ba0107a42c097574122fa2cfeb, 패키지 트리 c12279ef645847d2da117220698f60f7e0135835
- wheel SHA-256 ea21864e2b446c450a15e82f6165ab69993e0eef2c50d5b8636f4733f66a3631, sdist SHA-256 ee5043d3d70d66a9668c8d30805d5bef10dfaf28e79b3c0ae7474c53717ac728
- 패키지 파일 182개, RECORD 해시 188개, 호스트 입력 태그 6f2884aec906ae2a.
- 두 backend 사본을 같은 wheel과 대조했다. 이미지 빌드와 배포는 별도 작업이다.

## 이전 기록

# Common Python py-v1.9.2

- Common 83dbe7af6904a31036fdcffad8e2b9b2ec825bf3, 패키지 트리 f8f90ce96054bc987381013d20140b10cf64f47a
- wheel SHA-256 8018bb392f3fec2d994200a9b725f33392828b3edf64fa00e30a2617ca964dc6, sdist SHA-256 aa9c9a1fcb91735f0b14bbe8cbbb6cefc156ab92eab234604c54ffc836064584
- 패키지 파일 158개, RECORD 해시 164개, 호스트 입력 태그 34068f25e989c144.
- 두 backend 사본을 같은 wheel과 대조했다. 이미지 빌드와 배포는 별도 작업이다.

## 이전 기록

# Common Python py-v1.9.1

- Common 4ac3230964295d161f95fa0fb1b03221f850bc22, 패키지 트리 060b42954593f880a8dcaebdc602500c4fdc5773
- wheel SHA-256 a397728e734dc17b9e8c3fe71c3ad4040213b4e511521f414dfa733921cb1910, sdist SHA-256 beb6e83a7835b94e6341576bdc6c9ca272b49fb834e6b1e9b0f260c8dc41ba9a
- 패키지 파일 156개, RECORD 해시 162개, 호스트 입력 태그 68f9ee184b77039d.
- 두 backend 사본을 같은 wheel과 대조했다. 이미지 빌드와 배포는 별도 작업이다.

## 이전 기록

# Common Python py-v1.9.0

- Common 커밋 bb84a156bec1303ebc87a3ed6e4f478e58dcb6bb, 패키지 트리 56bf136adc3494f26258e7d92ab9d976a100b5a2
- 루트 .gitignore를 포함한 Git archive에서 uv 0.11.21로 두 번 빌드해 두 산출물의 바이트를 대조했다.
- wheel SHA-256 bc440620a1cca4f8d12a0f41e629522ae3da25326b24e91df9c0a55ee52bd066, sdist SHA-256 487454294e15fdedd73162978204b1ea7484f0e2d7a69f345a4c7de77728663e
- 패키지 파일 152개 원본 대조, RECORD 해시 158개. 호스트 입력 태그 ff4ba7be43aa710b.
- backend 일반·백업 사본 모두 같은 wheel 증명과 대조한다. 이미지 빌드·배포는 별도 작업이다.

## 이전 기록

# Common Python 1.8.1

- 릴리스 [py-v1.8.1](https://github.com/digitie/kor-travel-common/releases/tag/py-v1.8.1), 태그 커밋 ca529b50ebd9927924f54f7bb13b8f7bb27dd29f(Common #263 머지), 패키지 트리 62f83c73d82c98de6a1453849ccbd615bc905471
- wheel SHA-256 439097879e3cf50e0f914165ada0b014703bc9a5fb1b7c2e009665cf0e7e9a3a(573263바이트), sdist SHA-256 dbf4b6b62a6c408459a0d11e5eef1419fff4ee2418490dc27b1a3000205ccc46 — 릴리스 SHA256SUMS와 같다(같은 릴리스 파일이라 전송 무결성만 뜻한다).
- 출처 증명: 릴리스 sdist를 python:3.13-slim·uv 0.11.21로 두 번 `uv build --wheel`한 wheel이 서로·릴리스 자산과 SHA-256까지 같다(METADATA·entry point·RECORD 포함 전체).
- wheel의 패키지 파일 138개를 태그 커밋의 Git blob과 바이트로 대조했고 RECORD 해시 144개를 검증했다. 호스트 입력 태그 f44779a480ae6a47.
- 이 이미지가 실제로 import하는 모듈(`daemon_pool`·`dagster_webserver`·두 SQLAlchemy plugin·`__init__`)과 console/plugin entry point, core 의존성(없음)은 1.6.0과 바이트·선언이 같다. 1.6.0 이후의 변경(바뀐 모듈 17개·새 모듈 52개)은 이 이미지가 import하지 않는 모듈과 extra뿐이다.

## 이전 기록

# Common Python 1.6.0

- 제작 커밋 04c7ea365623bf6ef3ea04fb925e89f028d862f2, 트리 de627eebadd14517894c25699878f86b531f956c
- wheel SHA-256 fe05b9ad931e6ee1a6eb1254873eef9d232f09e776bec7d51accc282f09ab5fa, sdist SHA-256 1f3db4756279000733d87aafe4e9724b38ed99c7cdff7af2e362b457aa2bcb64
- Git 패키지 파일 86개, RECORD 해시 92개 대조. 호스트 입력 태그 9d2cd0325f2c8e7e.
- WSL에서 두 번 제작한 패키지가 일치했다. 양쪽 플랫폼 이미지는 이 태그로 각각 제작한다.

## 이전 기록

# Common Python 1.3.0 후보

- 제작 커밋 52fab28e32f3caa629ef3532165cb8e02c93fe7b, 트리 7d46dceeaecf5c24d5b018672b8a76545219015b
- wheel SHA-256 fc3538f61bbf9da010fb8fd92a533448da85fe4e37c4f3e2ee120f562f921800, sdist SHA-256 ebbe7c97c09df079c2fac858e29102d889c3d61e7287d9b83b647e4ad18ce57b
- Git 패키지 파일 84개, RECORD 해시 90개 대조. 호스트 입력 태그 6284fab3c629a8d5.
- 배포본 재빌드·이미지 제작·배포는 이 기록의 범위에서 제외한다.

## 이전 기록

# Common Python 1.2.0 후보 갱신

- 제작 커밋 51691c4120f47f480f2f84f287ae6ef9236711a6, 트리 827889dfed7d19de6d2e53e9cdac8b772593bae7
- wheel SHA-256 7afb1140ac49937683331f0bad698257c2afbd6e58f2c3238480ba2b5a64e48e, sdist SHA-256 f4495b6842548b36e53bff24d128b5a95c29681a5868a15d2d6083e56fd678ac
- Git 패키지 파일 81개, RECORD 해시 87개 대조. 호스트 입력 태그 ef45c57a8c7ab2a1.
- 미발행 #203 제작본을 교체했다. 이미지 제작·배포는 제외한다.

## 이전 기록

# Common Python 1.2.0 후보

- 제작 커밋 786849af9df78b69ff38a9521f3c4a03e09f177d, 트리 827889dfed7d19de6d2e53e9cdac8b772593bae7
- wheel SHA-256 475430fef3f45c47b341be7723f94fc6f74b6fcfc5eb35ebe9b9926f8e0fc0b9, sdist SHA-256 b914dc3e45f847809d23e04e0faa051bf4d4d7dc0b0215493f8a82523f970e0d
- Git 패키지 파일 81개, RECORD 해시 87개 대조. 호스트 입력 태그 f4dfb7de51e28017.
- 배포본 재빌드·이미지 제작·배포는 이 기록의 범위에서 제외한다.

## 이전 기록

# Common Python 1.0.0 후보

[제작 커밋 c0001652f24c51ab06c81183c116f28db0c7470e](https://github.com/digitie/kor-travel-common/tree/c0001652f24c51ab06c81183c116f28db0c7470e/packages/py/kor-travel-common)의 패키지 트리는 `83ea8d94de3bff80e6da7b059a90099f8adbec15`다. 커밋 시각으로 재빌드한 wheel은 제공본과 바이트가 일치한다.
패키지 파일 72개와 RECORD 해시 78개를 검증했다. wheel SHA256은 `c1196ad2294f927bcddaa7a0c0c5b836a0b6dbfd001db7cdd9a25dd9a76ca883`, 재빌드한 소스 배포본 SHA256은 `c6f298b819fb0cab0a95015a7894ee5751c51b6a7c36953bebb225d0bcfd5ebc`다.

Common #193·#194를 포함한 미발행 후보다. [카탈로그와 CI 정책](https://github.com/digitie/kor-travel-common/tree/2a2fbb8cab5ab21e5c19d117e9d9deba3d56d746)의 Python 제작 커밋과 패키지 트리를 `common-source.json`에 대조했다.
직전 후보와 비교하면 패키지 안에서 바뀐 파일은 `ops/` 아래의 이벤트·가림 처리와 실시간 연결 계약에 한정된다. 데몬 연결 풀, 웹서버 진입점, 하트비트와 의존성은 그대로다.
저장소 마이그레이션·데몬·웹서버가 같은 wheel을 포함하므로 세 서비스의 이미지 태그는 모두 `08c4cfb2131cd7ab`로 바뀐다. 이 기록은 이미지 제작이나 운영 적용을 뜻하지 않는다.

## 이전 1.0.0 후보

[제작 커밋 459a50724984e2c7e5df5d9cabded11d997f8abd](https://github.com/digitie/kor-travel-common/tree/459a50724984e2c7e5df5d9cabded11d997f8abd/packages/py/kor-travel-common)의 패키지 트리는 `5ad9e705c4c372d0b078aad0779fe48b02933496`다. 커밋 시각으로 재빌드한 wheel은 제공본과 바이트가 일치한다.
패키지 파일 72개와 RECORD 해시 78개를 검증했다. wheel SHA256은 `ccf8ac66b7ce19bb7cacff5099d1e3fa230836e0739017700b673bd4f89f0212`, 재빌드한 소스 배포본 SHA256은 `ac1849dd55d6efe20837098065c3f00bd196412c5738af41ecc7c0d66662dade`다.

## Common Python dev13 이전 판

[공식 배포본](https://github.com/digitie/kor-travel-common/releases/tag/py-v0.1.0.dev13)의 wheel과 소스 배포판을 SHA256SUMS로 검증했다.
커밋 `4b82bbe2ab5b5c241e37823a75721954820a1f1f`에서 재빌드한 wheel의 SHA256도 `f89dbdf869b5d2bd9dfc83fcbe6b6fa0f35c09448a10548d79f3ad6a4a8a97e5`로 일치한다. 패키지 파일 53개를 원본과 대조했다.

## 이전 판 dev12 전체 wheel 출처

- [GitHub 사전 릴리스 py-v0.1.0.dev12](https://github.com/digitie/kor-travel-common/releases/tag/py-v0.1.0.dev12)에서 받은 원본 파일은 `kor_travel_common-0.1.0.dev12-py3-none-any.whl`(221949바이트)이다.
- SHA256 `8d991496bc4a50e6238bff8ad66a88ab0740902b848009d45530f25711ef2343`은 GitHub 발행 자산 및 SHA256SUMS와 일치한다.
- [Common #144 병합 소스](https://github.com/digitie/kor-travel-common/tree/60630ba77514cca51330f52975485543ae51abc1/packages/py/kor-travel-common)와 [#145 정책](https://github.com/digitie/kor-travel-common/pull/145)의 소스 커밋은 `60630ba77514cca51330f52975485543ae51abc1`이며 패키지 트리는 `0d93c274683820afa32b4b6ec6c0f8d3c83d3ebc`이다.
- dev11에서 ops/alert_delivery.py와 ops/dagster_bridge.py만 바뀌었다. 호스트 진입점과 의존성은 동일하며 추가 DB 마이그레이션은 없다.
- WSL ext4에서 발행된 sdist로 wheel을 두 번 재빌드해 원본과 바이트 단위로 대조했다. common-source.json에 재현 방법, RECORD 검증 행 수(56개)와 소스에 대조한 패키지 파일 51개의 해시를 기록했다.
- GPL-3.0-or-later, Copyright 2026 Youn-sok Choi (digitie). dist-info/licenses에 LICENSE와 NOTICE가 포함된다.

## 이전 판(py 0.1.0.dev11)

- [GitHub 사전 릴리스 py-v0.1.0.dev11](https://github.com/digitie/kor-travel-common/releases/tag/py-v0.1.0.dev11)에서 받은 원본 파일은 `kor_travel_common-0.1.0.dev11-py3-none-any.whl`(221510바이트)이다.
- SHA256 `bdbcd9815f0b950f4952ae4a9bc44fd7e354e646cac499fe5f3a46e1f2e9f909`은 GitHub 자산, SHA256SUMS 및 [Common 발행 기록](https://github.com/digitie/kor-travel-common/blob/f980f25ff41ac7f59d3df5fada771bd680308b26/docs/evidence/releases/py-0.1.0.dev11.md)과 일치한다.
- [태그의 소스](https://github.com/digitie/kor-travel-common/tree/7094ab8473282b5bb6443fde0a57171f3cb87ccc/packages/py/kor-travel-common)는 Common #134 병합 커밋 `7094ab8473282b5bb6443fde0a57171f3cb87ccc`이다. Python 정책의 `1f839239affa23217bfd9f0f0a19d1cb9b542fa3`과 패키지 트리 `90e2c0599ed8cefc7ddfe56def01e897ab2128f8`가 같다.
- dev8 대비 dagster_ops.py, http.py와 ops 패키지가 바뀌었다. 호스트의 daemon_pool, dagster_webserver, 두 SQLAlchemy 플러그인, heartbeat 및 진입점은 동일하다. 추가 기능이나 새 DB 스키마는 활성화하지 않는다.
- WSL ext4에서 같은 트리로 두 번 재빌드해 원본 해시와 대조했다. common-source.json에 재현 방법, RECORD 검증 행 수(56개)와 소스에 대조한 패키지 파일 51개의 해시를 기록했다.
- GPL-3.0-or-later, Copyright 2026 Youn-sok Choi (digitie). 원본을 수정하지 않았으며 dist-info/licenses에 LICENSE와 NOTICE가 포함된다.

## 이전 판(py 0.1.0.dev8)

- Origin: https://github.com/digitie/kor-travel-common/tree/060ee844b6e57db68b17a32344201e41b9316315/packages/py/kor-travel-common
- source/product REV: 060ee844b6e57db68b17a32344201e41b9316315 (Common #116 병합 커밋, py 0.1.0.dev8 — GitHub prerelease
  `py-v0.1.0.dev8` 자산, packageTree a2344e4d3cae2608d21db4747c2f1c4fa0e7c16c, 릴리스 기록 Common #119 `02d08af8`)
- dev8 변경: 운영 콘솔 P0b(`ops` 패키지의 동작 멱등 저장소·로그/요청 로그·`RequestIdMiddleware`, 이 이미지는 import하지 않는다).
  dev7 package 파일 중 바뀐 것은 `ops/calllog.py`·`ops/live.py`뿐이고 추가는 `ops/` 6개다. 이 이미지가 쓰는 모듈(`daemon_pool`·
  `dagster_webserver`·두 SQLAlchemy plugin·`heartbeat` 등 `ops` 밖 전부)은 dev7과 byte 같다. entrypoint·plugin·core 의존성(없음)도 같다.
- 파일: kor_travel_common-0.1.0.dev8-py3-none-any.whl
- SHA256: 50b77b849c316c21956068efe7630d3df37b3fb3beba04746de254ea8145e376 (release 자산·SHA256SUMS·Common 릴리스 기록과 같다)
- 크기: 194632B
- SPDX-License-Identifier: GPL-3.0-or-later; 저작권2026 Youn-sok Choi (digitie).
- Modified: 없음. LICENSE/NOTICE가 dist-info/licenses에 동봉된다.
- 독립 재빌드: release source(060ee84 git archive)를 python:3.13·uv 0.11.21로 두 번 `uv build`한 wheel이 서로·release 자산과 byte 동일.
- RECORD nonself 53행 hash/size, package 48개 SHA를 common-source.json에 기록했다.
- 실제SDK/PG/신호·운영CPU·소비자 배포는 이 정적 검증과 별도다.

## 이전 판(py 0.1.0.dev7)

- Origin: https://github.com/digitie/kor-travel-common/tree/088fa9450471b5317580f0c23139633115a1728e/packages/py/kor-travel-common
- source/product REV: 088fa9450471b5317580f0c23139633115a1728e (Common #115 병합 커밋 — #114 포함, py 0.1.0.dev7 — GitHub prerelease
  `py-v0.1.0.dev7` 자산, packageTree e43de92a030c98d193af038e68a0d4a5b653bf34)
- dev7 변경: heartbeat check가 앞 컨테이너 실행·앞 부팅의 파일로 새 writer를 죽이지 않는다(H1 적대 리뷰 P1, `heartbeat.py`)와 운영
  콘솔 P0 `ops` 패키지·`http.bounded_request` 호출 로그 인자(이 이미지는 import하지 않는다). dev6 package 파일 중 바뀐 것은
  `heartbeat.py`·`http.py`뿐이고, 이 이미지가 쓰는 모듈(`daemon_pool`·`dagster_webserver`·두 SQLAlchemy plugin 등)은 dev6(=dev3)와 byte
  같다. entrypoint·plugin·core 의존성(없음)도 같다.
- 파일: kor_travel_common-0.1.0.dev7-py3-none-any.whl
- SHA256: bc1b156bf7d80f20d205f25fe360e3e0bfbb346ea10c34ae24328de475220171 (release 자산 digest·SHA256SUMS와 같다)
- 크기: 176313B
- SPDX-License-Identifier: GPL-3.0-or-later; 저작권2026 Youn-sok Choi (digitie).
- Modified: 없음. LICENSE/NOTICE가 dist-info/licenses에 동봉된다.
- 독립 재빌드: release source(088fa94 git archive)를 python:3.13·uv 0.11.21로 두 번 `uv build`한 wheel이 서로·release 자산과 byte 동일.
- RECORD nonself 47행 hash/size, package 42개 SHA를 common-source.json에 기록했다.
- 실제SDK/PG/신호·운영CPU·소비자 배포는 이 정적 검증과 별도다.

## 이전 판(py 0.1.0.dev6)

- Origin: https://github.com/digitie/kor-travel-common/tree/cda3c1a7fcdc64acde9a2ab6b2cfeebf35bc73c1/packages/py/kor-travel-common
- source/product REV: cda3c1a7fcdc64acde9a2ab6b2cfeebf35bc73c1 (Common #111, py 0.1.0.dev6 — GitHub prerelease `py-v0.1.0.dev6` 자산,
  packageTree 76eee32098318f26afad1fcf9417ad147780598b)
- dev6 변경(H1): heartbeat 파일 healthcheck(`kortravelcommon.heartbeat`·`dagster_heartbeat`). dev4·dev5의 주소 갱신 count·Dagster run
  런타임(`dagster_runtime`·`dagster_retry`·`process_role`·`prometheus_multiprocess`, `build_bytecode --source`)을 포함한다. 이 이미지가
  쓰는 모듈(`daemon_pool`·`dagster_webserver`·두 SQLAlchemy plugin·`dagster`·`deadline`·`pg_errors` 등 dev3 package 파일 20개)은 dev3와
  byte 같다 — 바뀐 dev3 파일은 `build_bytecode.py`(이 이미지는 자체 `build-bytecode.py` 원문을 쓴다)와 `reverse_address.py`(미사용)뿐이다.
  entrypoint·plugin·core 의존성(없음)은 dev3와 같다.
- 파일: kor_travel_common-0.1.0.dev6-py3-none-any.whl
- SHA256: b85e56d67002edc94304c68b5183768a208c6872d90ba71c6cdd291c9a8b7f22 (release 자산 digest·SHA256SUMS와 같다)
- 크기: 117231B
- SPDX-License-Identifier: GPL-3.0-or-later; 저작권2026 Youn-sok Choi (digitie).
- Modified: 없음. LICENSE/NOTICE가 dist-info/licenses에 동봉된다.
- 독립 재빌드: release source(cda3c1a git archive)를 python:3.13·uv 0.11.21로 두 번 `uv build`한 wheel이 서로·release 자산과 byte 동일.
- RECORD nonself 33행 hash/size, package 28개 SHA를 common-source.json에 기록했다.
- 실제SDK/PG/신호·운영CPU·소비자 배포는 이 정적 검증과 별도다.

## 이전 판(py 0.1.0.dev3)

- Origin: https://github.com/digitie/kor-travel-common/tree/aefdc8695aecc09fd73c97c083b00e6379681c07/packages/py/kor-travel-common
- source/product REV: aefdc8695aecc09fd73c97c083b00e6379681c07 (Common #95, py 0.1.0.dev3 — GitHub prerelease `py-v0.1.0.dev3` 자산,
  packageTree 10aec3730cf1ac19af132424ab7da4d548d09dff)
- dev3 변경: 공용 Dagster 실행 상태·제어 계약 `kortravelcommon.dagster_ops` 추가(소유 코드 위치·저장소 확인 강제 취소,
  원본 설정·전체 실행 계획 대조 실패 실행 재실행, 데몬 하트비트·오류 유형 파싱). 새 모듈 하나뿐이고 dev2의 기존 21개
  package 파일·entrypoint·SQLAlchemy plugin·의존성은 byte/선언 모두 그대로다. 이 이미지의 webserver·daemon·migrate는
  `dagster_ops`를 import하지 않는다(소비자 코드가 쓰는 계약).
- dev2(f1faf56) 변경도 포함: daemon 연결 풀 대기를 수명 잠금 밖으로(대기 1→10초), 크기·대기 env(`KOR_TRAVEL_DAGSTER_DAEMON_POOL_SIZE`·
  `_MAX_OVERFLOW`·`_TIMEOUT_SECONDS`, 기본 4·4·10), webserver storage pre-ping(opt-in `KOR_TRAVEL_DAGSTER_WEBSERVER_POOL_PRE_PING=1`).
  dev1(ec5e168)의 pool 2+2→4+4와 재시도 sensor 수정도 포함한다.
- daemon pool 제품92d5cf16ad85c2b6cdd0140226066374ae345917 / native submit 제품89291f36d731ab906161b96757522e1cd833b4ef.
- 파일: kor_travel_common-0.1.0.dev3-py3-none-any.whl
- workspace 갱신 제품29d6e7dacc49b9578822fe88d18205bafa238867. 기존 pool·native submit을 포함한다.
- SHA256: 4b282edf503bdb6aee128dde792cb841b3e88f78bbeb8310e4c7cf9aa287eb80 (release 자산 digest·SHA256SUMS와 같다)
- 크기: 86933B
- SPDX-License-Identifier: GPL-3.0-or-later; 저작권2026 Youn-sok Choi (digitie).
- Modified: 없음. LICENSE/NOTICE가 dist-info/licenses에 동봉된다.
- 독립 재빌드: release sdist(내용 51개 파일이 aefdc86 Git archive와 byte 동일)를 python:3.12-slim·3.13-slim의 uv 0.11.21
  (hatchling 1.33.0)로 `uv build --wheel`한 wheel이 byte 동일하다. Git archive에서 직접 빌드한 wheel은 zip 파일 mode
  (0664 대 0644)만 다르다 — 설치된 파일 내용과 RECORD는 같다.
- RECORD nonself27행 hash/size, package22개의 Git bytes와
  정식 daemon/webserver console entrypoint·SQLAlchemy plugin 둘(daemon pool·webserver pre-ping)을 대조했다.
- 상세 package SHA는 common-source.json이다. 수제 metadata/부분모듈 snapshot은 쓰지 않는다.
- 실제SDK/PG/신호·운영CPU·소비자 배포는 이 정적 검증과 별도다.
