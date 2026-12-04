import { useEffect } from "react"
import { useToast } from "@/hooks/use-toast"
import {
  Toast,
  ToastClose,
  ToastDescription,
  ToastProvider,
  ToastTitle,
  ToastViewport,
} from "@/components/ui/toast"

// tempo na tela: aviso comum some em 4 s; erro fica um pouco mais (7 s)
const DURATION_MS = 4000
const DESTRUCTIVE_DURATION_MS = 7000

export function Toaster() {
  const { toasts, dismiss } = useToast()

  // some sozinho depois de alguns segundos (mesmo com o mouse em cima ou a
  // janela sem foco, quando o temporizador do Radix fica pausado)
  useEffect(() => {
    const timers = toasts
      .filter((t) => t.open !== false)
      .map((t) =>
        window.setTimeout(
          () => dismiss(t.id),
          t.variant === "destructive" ? DESTRUCTIVE_DURATION_MS : DURATION_MS
        )
      )
    return () => timers.forEach((id) => window.clearTimeout(id))
  }, [toasts, dismiss])

  // clicar em qualquer lugar da tela (fora do aviso) fecha o aviso
  useEffect(() => {
    if (!toasts.some((t) => t.open !== false)) return
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Element | null
      if (target?.closest?.("[data-toast-viewport]")) return
      dismiss()
    }
    document.addEventListener("pointerdown", onPointerDown, true)
    return () => document.removeEventListener("pointerdown", onPointerDown, true)
  }, [toasts, dismiss])

  return (
    <ToastProvider duration={DURATION_MS}>
      {toasts.map(function ({ id, title, description, action, ...props }) {
        return (
          <Toast key={id} {...props}>
            <div className="grid gap-1">
              {title && <ToastTitle>{title}</ToastTitle>}
              {description && (
                <ToastDescription>{description}</ToastDescription>
              )}
            </div>
            {action}
            <ToastClose />
          </Toast>
        )
      })}
      <ToastViewport data-toast-viewport="" />
    </ToastProvider>
  )
}
