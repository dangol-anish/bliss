import { AlertDialog } from "radix-ui";
import { Button } from "./button";

export function ConfirmAction({ open, onClose, title, description, onConfirm, confirmLabel, returnFocus }) {
  return (
    <AlertDialog.Root open={open} onOpenChange={next => { if (!next) onClose(); }}>
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="fixed inset-0 z-50 bg-black/80" />
        <AlertDialog.Content onCloseAutoFocus={returnFocus && (event => { event.preventDefault(); returnFocus.current?.focus(); })} className="fixed left-1/2 top-1/2 z-50 grid w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 gap-4 rounded-xl bg-neutral-950 p-5 text-foreground shadow-2xl">
          <AlertDialog.Title className="text-lg font-semibold">{title}</AlertDialog.Title>
          <AlertDialog.Description className="break-words text-sm text-muted-foreground">{description}</AlertDialog.Description>
          <div className="flex justify-end gap-2">
            <AlertDialog.Cancel asChild><Button variant="outline">Cancel</Button></AlertDialog.Cancel>
            <AlertDialog.Action asChild>
              <Button variant="destructive" className="hover:bg-[#dc2626] hover:text-white dark:hover:bg-[#dc2626]" onClick={onConfirm}>{confirmLabel}</Button>
            </AlertDialog.Action>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
