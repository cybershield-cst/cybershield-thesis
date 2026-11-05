import { Geist, Geist_Mono } from "next/font/google";
import SiteFooter from "@/components/SiteFooter";
import SiteNav from "@/components/SiteNav";
import "./globals.css";

const sans = Geist({ subsets: ["latin"], variable: "--font-sans" });
const mono = Geist_Mono({ subsets: ["latin"], variable: "--font-mono" });

export const metadata = { title: "CyberShield Transfer" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className={`${sans.variable} ${mono.variable}`}>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem("cst-theme");if(t==="dark"||t==="light"){document.documentElement.setAttribute("data-theme",t);}var c=localStorage.getItem("cst-nav-collapsed");if(c==="true"){document.documentElement.setAttribute("data-nav-collapsed","true");}}catch(e){}})();`,
          }}
        />
      </head>
      <body>
        <SiteNav />
        <div className="site-layout-wrapper">
          <div className="site-main">{children}</div>
          <SiteFooter />
        </div>
      </body>
    </html>
  );
}
