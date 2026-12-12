import { onTestFinished, vi } from 'vitest'

/**
 * setup.ts's stand-in for showModal()/close() never moves focus. Browsers do: showModal()
 * remembers the focused element and close() focuses it again, but only while the dialog
 * is still modal (in the document) or holds focus (HTML spec, "close the dialog" and the
 * dialog removing steps). This models that for one test, so focus return can be checked.
 */
export function dialogsRestoreFocusAsBrowsersDo() {
  const proto = HTMLDialogElement.prototype
  const original = { showModal: proto.showModal, close: proto.close }
  const previous = new WeakMap<HTMLDialogElement, Element | null>()
  proto.showModal = function showModal(this: HTMLDialogElement) {
    previous.set(this, document.activeElement)
    this.setAttribute('open', '')
  }
  proto.close = function close(this: HTMLDialogElement) {
    const wasModal = this.isConnected // removing a modal dialog from the document ends its modal state
    const focusInside = this.contains(document.activeElement)
    this.removeAttribute('open')
    const element = previous.get(this)
    previous.delete(this)
    if (element instanceof HTMLElement && (wasModal || focusInside)) element.focus()
  }
  onTestFinished(() => {
    proto.showModal = original.showModal
    proto.close = original.close
  })
}

/**
 * jsdom lays nothing out and never scrolls. This models what the schedule's scrolling
 * relies on: elements are laid out (offsetParent), the page is taller than the window,
 * window.scrollTo moves the scroll position, and the page fires scroll events.
 * `calls` are the positions the app asked for; `scrollByUser` is the employee scrolling.
 */
export function pageScrolls(options: { pageHeight?: number } = {}) {
  const position = { x: 0, y: 0 }
  const calls: { top: number; behavior?: ScrollBehavior }[] = []
  const descriptors = {
    scrollX: Object.getOwnPropertyDescriptor(window, 'scrollX'),
    scrollY: Object.getOwnPropertyDescriptor(window, 'scrollY'),
    scrollTo: Object.getOwnPropertyDescriptor(window, 'scrollTo'),
  }
  Object.defineProperty(window, 'scrollX', { configurable: true, get: () => position.x })
  Object.defineProperty(window, 'scrollY', { configurable: true, get: () => position.y })
  const move = (y: number) => {
    position.y = y
    window.dispatchEvent(new Event('scroll'))
  }
  Object.defineProperty(window, 'scrollTo', {
    configurable: true,
    writable: true,
    value: (options: ScrollToOptions) => {
      calls.push({ top: options.top ?? 0, behavior: options.behavior })
      move(options.top ?? 0)
    },
  })
  const height = vi
    .spyOn(document.documentElement, 'scrollHeight', 'get')
    .mockReturnValue(options.pageHeight ?? 5000)
  const laidOut = vi.spyOn(HTMLElement.prototype, 'offsetParent', 'get').mockReturnValue(document.body)
  // Every element sits at the top of the document, so on screen it is as far up as the page is scrolled.
  const boxes = vi
    .spyOn(Element.prototype, 'getBoundingClientRect')
    .mockImplementation(() => new DOMRect(0, -position.y, 0, 0))
  onTestFinished(() => {
    for (const [key, descriptor] of Object.entries(descriptors)) {
      if (descriptor) Object.defineProperty(window, key, descriptor)
      else delete (window as unknown as Record<string, unknown>)[key]
    }
    height.mockRestore()
    laidOut.mockRestore()
    boxes.mockRestore()
  })
  return {
    calls,
    get y() {
      return position.y
    },
    /** The employee scrolls (wheel, then the scroll itself). */
    scrollByUser(y: number) {
      window.dispatchEvent(new Event('wheel'))
      move(y)
    },
    /** The browser moves the scroll position by itself (e.g. the page became shorter). */
    browserClamps(y: number) {
      move(y)
    },
  }
}

/**
 * The clock's half-minute tick (useNow), made to fire on demand: every other timer
 * runs as usual. `tick` advances the clock and fires the ticks.
 */
export function controllableClockTick() {
  const ticks: (() => void)[] = []
  const realSetInterval = globalThis.setInterval
  const spy = vi.spyOn(globalThis, 'setInterval').mockImplementation(((handler: () => void, ms?: number) => {
    if (ms === 30_000) {
      ticks.push(handler)
      return 0 as unknown as ReturnType<typeof setInterval>
    }
    return realSetInterval(handler, ms)
  }) as typeof setInterval)
  onTestFinished(() => spy.mockRestore())
  return {
    tick(advanceMs = 30_000) {
      vi.setSystemTime(new Date(Date.now() + advanceMs))
      ticks.forEach((handler) => handler())
    },
  }
}

/** document.fonts.ready that resolves only when the test says so. */
export function fontsStillLoading() {
  let release: () => void = () => {}
  const ready = new Promise<void>((resolve) => (release = resolve))
  const descriptor = Object.getOwnPropertyDescriptor(document, 'fonts')
  Object.defineProperty(document, 'fonts', {
    configurable: true,
    value: { ready, addEventListener() {}, removeEventListener() {} },
  })
  onTestFinished(() => {
    if (descriptor) Object.defineProperty(document, 'fonts', descriptor)
    else delete (document as unknown as Record<string, unknown>).fonts
  })
  return { loaded: () => release() }
}

/** prefers-reduced-motion, and optionally the phone layout. jsdom has no matchMedia. */
export function mediaMatches(options: { phone?: boolean; reducedMotion?: boolean }) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches:
      (query === '(max-width: 639px)' && !!options.phone) ||
      (query === '(prefers-reduced-motion: reduce)' && !!options.reducedMotion),
    media: query,
    onchange: null,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    dispatchEvent: () => false,
  }))
}
