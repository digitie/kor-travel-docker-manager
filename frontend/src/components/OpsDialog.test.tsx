import { useState, type ComponentProps } from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import OpsDialog from './OpsDialog';

afterEach(cleanup);

function Harness({ removeTrigger, earlyFocus, ...props }: {
  removeTrigger?: boolean;
  earlyFocus?: boolean;
} & Pick<ComponentProps<typeof OpsDialog>, 'onOpenAutoFocus' | 'onCloseAutoFocus'>) {
  const [open, setOpen] = useState(false);
  return <main tabIndex={-1}>
    {(!removeTrigger || !open) && <button onClick={() => setOpen(true)}>패널 열기</button>}
    <button>다른 작업</button>
    {open && <OpsDialog onClose={() => setOpen(false)} {...props}>
      <button autoFocus={earlyFocus} onClick={() => setOpen(false)}>닫기</button>
    </OpsDialog>}
  </main>;
}

it.each([false, true])('키보드로 닫으면 호출 버튼으로 돌아간다 (내부 자동 초점 %s)', async (earlyFocus) => {
  const user = userEvent.setup();
  render(<Harness earlyFocus={earlyFocus} />);
  const trigger = screen.getByRole('button', { name: '패널 열기' });
  await user.tab();
  await user.keyboard('{Enter}');
  expect(await screen.findByRole('button', { name: '닫기' })).toHaveFocus();
  await user.keyboard('{Escape}');
  await waitFor(() => expect(trigger).toHaveFocus());
});

it('닫힌 메뉴의 호출 버튼이 사라지면 본문으로 돌아간다', async () => {
  const user = userEvent.setup();
  render(<Harness removeTrigger />);
  const main = screen.getByRole('main');
  await user.click(screen.getByRole('button', { name: '패널 열기' }));
  await user.click(await screen.findByRole('button', { name: '닫기' }));
  await waitFor(() => expect(main).toHaveFocus());
});

it.each([true, false])('호출자가 닫으면서 옮긴 초점을 뺏지 않는다 (기본 동작 취소 %s)', async (prevent) => {
  const user = userEvent.setup();
  const onOpenAutoFocus = vi.fn();
  const onCloseAutoFocus = vi.fn((event: Event) => {
    if (prevent) event.preventDefault();
    screen.getByRole('button', { name: '다른 작업' }).focus();
  });
  render(<Harness onOpenAutoFocus={onOpenAutoFocus} onCloseAutoFocus={onCloseAutoFocus} />);
  await user.click(screen.getByRole('button', { name: '패널 열기' }));
  expect(onOpenAutoFocus).toHaveBeenCalledOnce();
  await user.keyboard('{Escape}');
  await waitFor(() => expect(onCloseAutoFocus).toHaveBeenCalledOnce());
  expect(screen.getByRole('button', { name: '다른 작업' })).toHaveFocus();
});
