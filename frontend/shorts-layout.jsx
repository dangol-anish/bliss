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
