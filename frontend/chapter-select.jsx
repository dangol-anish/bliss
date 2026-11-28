import { Label } from "./ui/label";
import { NativeSelect } from "./ui/native-select";
import { fieldControlClass } from "./ui/input";
import { cn } from "./ui/cn.js";

export function ChapterSelect({ id, label, options, placeholder, ...props }) {
  return (
    <div className="grid min-w-0 gap-2">
      <Label htmlFor={id}>{label}</Label>
      <NativeSelect id={id} className={cn(fieldControlClass, "pr-8", !props.value && "text-muted-foreground")} {...props}>
        <option value="">{placeholder}</option>
        {options.map((name) => <option key={name} value={name}>{name}</option>)}
      </NativeSelect>
    </div>
  );
}
