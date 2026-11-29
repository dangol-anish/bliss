import * as React from "react"
import { cn } from "./cn.js"
import { fieldControlClass } from "./input"

function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return <textarea data-slot="textarea" className={cn(fieldControlClass, "h-auto min-h-16 py-2", className)} {...props} />
}

export { Textarea }
