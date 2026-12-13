import type { Metadata } from "next";
import { Suspense } from "react";
import { Inter, JetBrains_Mono } from "next/font/google";
import { GeistSans } from "geist/font/sans";
import "./globals.css";
import { AppStateProvider, ThemedToaster } from "@/components/app-state";
import { MobileNav, Sidebar } from "@/components/shell";
import { PageTracker } from "@/components/page-tracker";

const inter = Inter({ variable: "--font-inter", subsets: ["latin"] });
const mono = JetBrains_Mono({ variable: "--font-jetbrains", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Yardstick",
  description: "Measure what your AI models and agents deliver, what they cost, and where they fail.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`dark ${inter.variable} ${GeistSans.variable} ${mono.variable} h-full antialiased`}
      suppressHydrationWarning
    >
      <body className="min-h-full">
        <AppStateProvider>
          <div className="flex min-h-screen">
            <Suspense fallback={<div className="hidden w-[232px] shrink-0 border-r bg-sidebar md:block" />}>
              <Sidebar />
            </Suspense>
            <div className="min-w-0 flex-1">
              <Suspense fallback={null}>
                <MobileNav />
              </Suspense>
              <main className="mx-auto w-full max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8">{children}</main>
            </div>
          </div>
          <ThemedToaster />
          <Suspense fallback={null}>
            <PageTracker />
          </Suspense>
        </AppStateProvider>
      </body>
    </html>
  );
}
