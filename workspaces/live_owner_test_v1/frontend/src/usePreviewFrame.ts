import { useEffect, useRef } from 'react'

export default function usePreviewFrame() {
  const content = useRef<HTMLElement>(null)

  useEffect(() => {
    const element = content.current
    const frame = window.frameElement
    if (!element || !frame) return
    const parent = window.parent

    const alignDrawers = () => {
      const { top, bottom } = frame.getBoundingClientRect()
      const visibleTop = Math.max(0, -top)
      const visibleHeight = Math.min(bottom, parent.innerHeight) - Math.max(top, 0)
      element.style.setProperty('--preview-drawer-top', Math.round(visibleTop) + 'px')
      element.style.setProperty('--preview-drawer-height', Math.max(0, Math.floor(visibleHeight)) + 'px')
    }

    const observer = new ResizeObserver(() => {
      parent.postMessage({
        type: 'ledgerguard-case-preview-size',
        height: Math.ceil(element.getBoundingClientRect().height),
      }, window.location.origin)
    })
    observer.observe(element)
    const frameObserver = new ResizeObserver(alignDrawers)
    frameObserver.observe(frame)
    parent.addEventListener('scroll', alignDrawers, { passive: true })
    parent.addEventListener('resize', alignDrawers)
    alignDrawers()

    return () => {
      observer.disconnect()
      frameObserver.disconnect()
      parent.removeEventListener('scroll', alignDrawers)
      parent.removeEventListener('resize', alignDrawers)
    }
  }, [])

  return content
}
