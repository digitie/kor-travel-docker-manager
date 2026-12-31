"""앱 Compose의 렌더 결과를 메모리에서만 검사한다."""

import argparse
import json
import re
import sys
from urllib.parse import parse_qsl, urlsplit

DATABASES = {"transport": "fuel_ev_auth", "forest": "forest_auth"}
INVALID_INPUT = (KeyError, TypeError, ValueError, AttributeError, RecursionError)


def validate(document, group):
    prefix = group.upper() + "_MAP_AUTH_"
    env = document["services"]["backend"]["environment"]
    dsn, client, secret, pkce = (
        env[prefix + name]
        for name in (
            "DATABASE_URL",
            "GOOGLE_CLIENT_ID",
            "GOOGLE_CLIENT_SECRET",
            "PKCE_SECRET",
        )
    )
    if not all(
        isinstance(v, str) and v.strip() and v == v.strip()
        for v in (dsn, client, secret, pkce)
    ):
        raise ValueError
    if len(pkce.replace("$$", "$")) < 32 or pkce == secret:
        raise ValueError
    domain = env.get(prefix + "DOMAIN")
    if domain and not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain
    ):
        raise ValueError
    url = urlsplit(dsn)
    db = DATABASES[group]
    if (
        url.scheme != "postgresql+asyncpg"
        or not url.hostname
        or not url.password
        or url.username != db
        or url.path != "/" + db
        or url.fragment
        or any(
            k.lower() in {"user", "database", "dbname", "password", "host", "port"}
            for k, _ in parse_qsl(url.query, keep_blank_values=True)
        )
        or (url.port is not None and url.port == 0)
    ):
        raise ValueError

    # 허용한 키를 제외한 나머지를 검사해 별칭·빌드 인자·다른 컨테이너 유출도 막는다.
    for suffix in (
        "DATABASE_URL",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "PKCE_SECRET",
        "DOMAIN",
    ):
        env.pop(prefix + suffix, None)
    rest = json.dumps(document, ensure_ascii=False)
    for marker in (
        "TRANSPORT_MAP_AUTH_",
        "FOREST_MAP_AUTH_",
        "PINVI_FUEL_EV_AUTH_",
        "PINVI_FOREST_AUTH_",
        dsn,
        secret,
        pkce,
    ):
        if json.dumps(marker, ensure_ascii=False)[1:-1] in rest:
            raise ValueError


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=DATABASES)
    args = parser.parse_args()
    try:
        validate(json.load(sys.stdin), args.group)
    except INVALID_INPUT:
        sys.exit(
            "지도 인증 구성 오류. backend 전용 입력과 DB 대상, 중복 전달을 확인하세요."
        )
    print("지도 인증 구성 검사 통과")
