# 기존 허가와 외부 구성 요소 고지

전환 이전에 MIT 조건으로 제공한 코드의 고지를 보존한다. 외부 구성 요소에는 각 배포본의 라이선스와 저작권 고지가 적용된다.

## 기존 MIT 고지

```text

MIT License

Copyright (c) 2026 Youn-sok Choi

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

```

## 외부 구성 요소

아래 구성 요소에는 각 원본에 포함된 고지가 적용된다.

- [프런트엔드 배포본](frontend/vendor/kor-travel-common-PROVENANCE.md)의 `@kor-travel/ui`와 `@kor-travel/tokens`는 각 압축 파일의 `package/`에 `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md`와 `SHADCN_LICENSE`(MIT, Copyright (c) 2023 shadcn)를 포함한다.
- [Dagster 호스트의 Common 배포본](docker/dagster-host/vendor/README.md)은 wheel의 `.dist-info/licenses/`에 `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md`를 포함한다.
- [프런트엔드 보관본](frontend/vendor/) 중 `@radix-ui/react-focus-scope`는 `package/LICENSE`(MIT, Copyright (c) 2022 WorkOS), `lightningcss`는 `package/LICENSE`(MPL-2.0)와 `package/wasm/NAPI-WASM-NOTICE`(napi-wasm, MIT, Devon Govett)를 포함한다.
- `.agents/skills/`, `.claude/skills/`, `.opencode/skills/`의 PostgreSQL 자료는 원본 출처와 [Apache-2.0 전문](LICENSES/Apache-2.0.txt)을 함께 보존한다.
