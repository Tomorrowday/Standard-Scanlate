// manga_ui/app/layout.tsx

import type { Metadata, Viewport } from 'next'
import './globals.css'

export const metadata: Metadata = {
  title: 'Manga Translator',
  description: 'JP → RU manga translation workspace with OCR and translation tooling',
  icons: {
    icon: [
      {
        url: '/translator-ui/icon-light-32x32.png',
        media: '(prefers-color-scheme: light)',
      },
      {
        url: '/translator-ui/icon-dark-32x32.png',
        media: '(prefers-color-scheme: dark)',
      },
      {
        url: '/translator-ui/icon.svg',
        type: 'image/svg+xml',
      },
    ],
    apple: '/translator-ui/apple-icon.png',
  },
}

export const viewport: Viewport = {
  colorScheme: 'light dark',
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: 'white' },
    { media: '(prefers-color-scheme: dark)', color: 'black' },
  ],
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="en" className="dark bg-slate-900">
      <body className="antialiased">
        {children}
      </body>
    </html>
  )
}