import type { QueryClient } from '@tanstack/react-query';

/**
 * 같은 키의 쓰기가 도는 동안에는 새로 보내지 않는다. 진행 중 단추는 초점을 잃지 않게 native disabled로 막지 않으므로,
 * 연달아 누른 것과 Enter를 여기서도 거른다. 화면이 다시 그려지기 전에 온 두 번째 누름까지 막는다.
 */
export function startOnce(client: QueryClient, key: string, start: () => void): void {
  if (client.isMutating({ mutationKey: [key] }) === 0) start();
}
