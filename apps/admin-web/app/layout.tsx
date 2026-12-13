import type { Metadata } from "next"
import { Geist } from "next/font/google"
import { ThemeProvider } from "next-themes"

import { Toaster } from "@/components/ui/sonner"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ClearLegacyBotConfigStorage } from "@/components/clear-legacy-bot-config-storage"
import { RequestLocaleProvider } from "@/components/request-locale-provider"
import { cn } from "@/lib/utils"

import "./globals.css"

const geist = Geist({ subsets: ["latin"], variable: "--font-sans" })

export const metadata: Metadata = {
    title: "TeleBot Studio | Admin Portal",
    description: "Multi-tenant admin portal for creating and managing Telegram bots.",
    robots: { index: false, follow: false },
}

export default function RootLayout({ children }: LayoutProps<"/">) {
    return (
        <html lang="vi" className={cn("font-sans", geist.variable)} suppressHydrationWarning>
            <body>
                <ThemeProvider attribute="class" defaultTheme="dark" enableSystem={false}>
                    <ClearLegacyBotConfigStorage />
                    <RequestLocaleProvider>
                        <TooltipProvider>{children}</TooltipProvider>
                        <Toaster />
                    </RequestLocaleProvider>
                </ThemeProvider>
            </body>
        </html>
    )
}
