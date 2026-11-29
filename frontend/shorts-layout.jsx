import { AlertDialog } from "radix-ui";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Label } from "./ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { Separator } from "./ui/separator";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";

export const shortsColumns = "grid min-w-0 items-start gap-3 xl:grid-cols-[minmax(0,1.65fr)_minmax(18rem,0.85fr)]";

export function ShortsCard({ title, actions, children }) {
  return <Card className="min-w-0 gap-0 border-0 bg-neutral-950/50 py-0 text-foreground shadow-none">
    <CardHeader className="gap-1 px-4 py-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <CardTitle className="text-base">{title}</CardTitle>
        {actions}
      </div>
    </CardHeader>
    <Separator />
    <CardContent className="grid min-w-0 gap-3 p-4">{children}</CardContent>
  </Card>;
}

export function ShortsSelect({ id, label, value, placeholder, disabled, onValueChange, children }) {
  return <div className="grid min-w-0 gap-1.5">
    <Label htmlFor={id} className="text-xs text-muted-foreground">{label}</Label>
    <Select value={value} disabled={disabled} onValueChange={onValueChange}>
      <SelectTrigger id={id}><SelectValue placeholder={placeholder} /></SelectTrigger>
      <SelectContent>{children}</SelectContent>
    </Select>
  </div>;
}

export function ShortsIcon({ label, icon: Icon, href, external, onClick, disabled, download, danger }) {
  return <Tooltip>
    <TooltipTrigger asChild>
      {href ? <Button asChild size="icon" variant="outline">
        <a href={href} target={external ? "_blank" : undefined} rel={external ? "noreferrer" : undefined}
          aria-label={label} onClick={onClick} download={download}>
          <Icon aria-hidden="true" />
        </a>
      </Button> : <Button type="button" size="icon" variant="outline" aria-label={label} onClick={onClick} disabled={disabled}
        className={danger ? "hover:bg-[#dc2626] hover:text-white dark:hover:bg-[#dc2626]" : undefined}>
        <Icon aria-hidden="true" />
      </Button>}
    </TooltipTrigger>
    <TooltipContent>{label}</TooltipContent>
  </Tooltip>;
}

export function ShortsDeleteDialog({ open, onClose, title, description, onDelete }) {
  return (
    <AlertDialog.Root open={open} onOpenChange={next => { if (!next) onClose(); }}>
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="fixed inset-0 z-50 bg-black/80" />
        <AlertDialog.Content className="fixed left-1/2 top-1/2 z-50 grid w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 gap-4 rounded-xl bg-neutral-950 p-5 text-foreground shadow-2xl">
          <AlertDialog.Title className="text-lg font-semibold">{title}</AlertDialog.Title>
          <AlertDialog.Description className="break-words text-sm text-muted-foreground">{description}</AlertDialog.Description>
          <div className="flex justify-end gap-2">
            <AlertDialog.Cancel asChild><Button variant="outline">Cancel</Button></AlertDialog.Cancel>
            <AlertDialog.Action asChild>
              <Button variant="destructive" className="hover:bg-[#dc2626] hover:text-white dark:hover:bg-[#dc2626]" onClick={onDelete}>Delete</Button>
            </AlertDialog.Action>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
