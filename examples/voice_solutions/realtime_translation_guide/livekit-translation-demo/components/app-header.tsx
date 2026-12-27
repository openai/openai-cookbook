"use client"

import * as React from "react"
import Image from "next/image"
import Link from "next/link"
import { MonitorIcon, MoonIcon, SunIcon } from "lucide-react"
import { useTheme } from "next-themes"

import { useMounted } from "@/hooks/use-mounted"
import { cn } from "@/lib/utils"

function subscribeMeetingState(onStoreChange: () => void) {
  window.addEventListener("realtime-translation:meeting-state", onStoreChange)

  return () => {
    window.removeEventListener(
      "realtime-translation:meeting-state",
      onStoreChange
    )
  }
}

function getMeetingStateSnapshot() {
  return document.body.dataset.meetingState === "connected"
}

function getServerMeetingStateSnapshot() {
  return false
}

function AppHeader() {
  const meetingConnected = React.useSyncExternalStore(
    subscribeMeetingState,
    getMeetingStateSnapshot,
    getServerMeetingStateSnapshot
  )

  return (
    <header
      className={cn(
        "flex h-16 shrink-0 items-center gap-2 bg-background px-3 text-foreground sm:px-6 lg:px-8",
        meetingConnected && "border-b border-border"
      )}
    >
      <RealtimeTranslationLogo />
      <ThemeToggle />
    </header>
  )
}

function RealtimeTranslationLogo() {
  return (
    <Link href="/" className="flex items-center gap-1">
      <Image
        src="/brand/chatgpt-blossom-black.svg"
        alt=""
        width={40}
        height={40}
        className="size-10 shrink-0 sm:size-14 dark:hidden"
      />
      <Image
        src="/brand/chatgpt-blossom-white.svg"
        alt=""
        width={40}
        height={40}
        className="hidden size-10 shrink-0 sm:size-14 dark:block"
      />
      <h1 className="self-center text-base leading-tight font-bold tracking-tight sm:text-2xl">
        Realtime Translation
      </h1>
    </Link>
  )
}

function ThemeToggle() {
  const { theme = "system", setTheme } = useTheme()
  const mounted = useMounted()
  const activeTheme = mounted ? theme : undefined

  return (
    <fieldset
      className="ms-auto flex shrink-0 items-center gap-1 rounded-full border border-border bg-background p-1"
      aria-label="Theme"
    >
      <ThemeModeButton
        active={activeTheme === "light"}
        ariaLabel="Use light mode"
        onClick={() => setTheme("light")}
      >
        <SunIcon />
      </ThemeModeButton>
      <ThemeModeButton
        active={activeTheme === "dark"}
        ariaLabel="Use dark mode"
        onClick={() => setTheme("dark")}
      >
        <MoonIcon />
      </ThemeModeButton>
      <ThemeModeButton
        active={activeTheme === "system"}
        ariaLabel="Use system mode"
        onClick={() => setTheme("system")}
      >
        <MonitorIcon />
      </ThemeModeButton>
    </fieldset>
  )
}

function ThemeModeButton({
  active,
  ariaLabel,
  children,
  onClick,
}: {
  active: boolean
  ariaLabel: string
  children: React.ReactNode
  onClick: () => void
}) {
  return (
    <button
      type="button"
      className={cn(
        "grid size-8 place-items-center rounded-full [&_svg]:size-4",
        active
          ? "bg-foreground text-background"
          : "text-muted-foreground hover:bg-accent hover:text-accent-foreground"
      )}
      aria-label={ariaLabel}
      aria-pressed={active}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

export { AppHeader }
