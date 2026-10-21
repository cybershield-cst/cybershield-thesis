import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";
import SiteFooter from "@/components/SiteFooter";
import SiteNav from "@/components/SiteNav";
import ThemeToggle from "@/components/ThemeToggle";
import "./globals.css";

const sans = Geist({ subsets: ["latin"], variable: "--font-sans" });
const mono = Geist_Mono({ subsets: ["latin"], variable: "--font-mono" });

export const metadata = { title: "CyberShield Transfer" };

function Mark() {
  // Shield in a blue tile: our own mark, in the flat single-accent style
  return (
    <svg className="mark" viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="5" fill="var(--blue)" />
      <path d="M12 5.5 17.5 7.5v4.3c0 3.4-2.3 5.9-5.5 6.9-3.2-1-5.5-3.5-5.5-6.9V7.5z" fill="var(--on-blue)" />
    </svg>
  );
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className={`${sans.variable} ${mono.variable}`}>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem("cst-theme");if(t==="dark"||t==="light"){document.documentElement.setAttribute("data-theme",t);}}catch(e){}})();`,
          }}
        />
      </head>
      <body>
        <header className="site">
          <Link href="/" className="brand">
            <Mark />
            <span>CyberShield</span>
          </Link>
          <div className="header-right">
            <SiteNav />
            <ThemeToggle />
          </div>
        </header>
        <div className="site-main">{children}</div>
        <SiteFooter />
      </body>
    </html>
  );
}
