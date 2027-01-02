## 2027-01-02 — feat: 내 차 정보를 백업에서 제외

- `pinvi`의 `app.car_*`와 `transport`의 `public.my_car_*`는 정의만 백업하고 행은 담지 않는다. 주기 백업과 복원 도구의 백업에 같은 목록을 쓴다.
  까닭과 복원 뒤의 동작은 [운영 배포 문서](prod-deployment.md)에 적었다.
