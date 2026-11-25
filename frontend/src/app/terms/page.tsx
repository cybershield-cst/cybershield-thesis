import { SoloShell } from "@/components/Brand";

export const metadata = { title: "Terms of Service · CyberShield" };

const SECTIONS = [
  { id: "s1", title: "1. Overview and Scope" },
  { id: "s2", title: "2. Ownership, Copyright, and Warranties" },
  { id: "s3", title: "3. Forensic Steganography and Attribution" },
  { id: "s4", title: "4. Storage, Security, and Key Custody" },
  { id: "s5", title: "5. Client Deliveries and Access Quotas" },
  { id: "s6", title: "6. AI Training and Mining Reservations" },
  { id: "s7", title: "7. Acceptable Use Policy" },
  { id: "s8", title: "8. Limitations of Liability and Academic Notice" },
  { id: "s9", title: "9. Contact and Updates" },
];

export default function TermsPage() {
  return (
    <SoloShell docLayout>
      <div className="doc-layout">
        <nav className="toc" aria-label="Contents">
          <span className="label">Contents</span>
          {SECTIONS.map((s) => (
            <a key={s.id} href={`#${s.id}`}>
              {s.title}
            </a>
          ))}
        </nav>

        <article className="prose">
          <span className="label eyebrow">Legal</span>
          <h1 className="h1">Terms of Service</h1>
          <p className="lead">
            Terms governing encrypted asset storage, forensic steganography, secure file delivery, and intellectual property protection on CyberShield.
          </p>

          <section id="s1">
            <h2>1. Overview and Scope</h2>
            <p>
              CyberShield provides encrypted storage, multi-layer forensic watermarking, and traceable one-time passcode delivery for anyone who stores and shares files. By accessing or using the platform, creating an account, uploading files, or downloading shared files, you agree to be bound by these Terms of Service.
            </p>
          </section>

          <section id="s2">
            <h2>2. Ownership, Copyright, and Warranties</h2>
            <p>
              You retain only the intellectual property rights, copyright, and moral rights you already hold in each asset uploaded to CyberShield (including RAW, TIFF, JPEG, and related digital negatives).
            </p>
            <p>By uploading any file to CyberShield, you represent and warrant that:</p>
            <ul>
              <li>You are the sole author and copyright owner of the asset, or you hold explicit legal license and authority to store and distribute the work.</li>
              <li>The content does not infringe upon third-party copyrights, trademarks, privacy rights, publicity rights, or trade secrets.</li>
              <li>You will confirm your ownership rights and accept these terms prior to enabling sharing or issuing client delivery links.</li>
            </ul>
          </section>

          <section id="s3">
            <h2>3. Forensic Steganography and Attribution</h2>
            <p>
              When you enable forensic watermarking for a delivery or share, CyberShield embeds imperceptible provenance markers into generated client proofs or delivered assets:
            </p>
            <ul>
              <li><b>Multi-Layer Defense</b>: Combines neural watermarking, discrete cosine transform (DCT) domain blocks, and C2PA cryptographically signed Content Credentials.</li>
              <li><b>Purpose</b>: Forensic watermarks are used exclusively for leak detection, recipient attribution, and copyright provenance verification during unauthorized redistribution investigations.</li>
              <li><b>No Ownership Transfer</b>: The embedding of forensic markers or metadata does not transfer any title, ownership, or intellectual property right to CyberShield.</li>
            </ul>
          </section>

          <section id="s4">
            <h2>4. Storage, Security, and Key Custody</h2>
            <p>
              Assets uploaded to CyberShield first land, unencrypted, in a separate staging area. Our servers then encrypt each file with its own key, store it in the vault, and delete the staged copy; if processing fails, the staged copy is deleted automatically, normally within about an hour and at most within a few days. Unlocking your files requires a server-held secret combined with your password or your account recovery key (or, for a recipient, their share link). While you are signed in, the service keeps your unlocked key for the session, itself encrypted with a server-held key, so it can open your files without asking for your password again. Because encryption happens on our servers rather than in your browser, CyberShield is not a zero-knowledge service: during a session, or while a share link is in use, the service processes your files unencrypted to generate previews, watermarks and deliveries.
            </p>
            <ul>
              <li><b>Master Files</b>: CyberShield is designed as a secure transfer and forensic delivery gateway. While encrypted vault backups are maintained, you remain responsible for preserving primary offline backups of your master camera originals.</li>
              <li><b>Authentication and Recovery</b>: You are responsible for safeguarding your credentials, two-factor authentication devices, and one-time emergency recovery codes. CyberShield cannot recover data if you lose both your authentication credentials and recovery keys.</li>
            </ul>
          </section>

          <section id="s5">
            <h2>5. Client Deliveries and Access Quotas</h2>
            <p>When sharing galleries or files with clients:</p>
            <ul>
              <li><b>One-Time Passcodes (OTP)</b>: Clients must verify access using short-lived passcodes delivered via email or pre-agreed channels.</li>
              <li><b>Download Quotas</b>: Delivery links enforce strict download quotas and expiration windows configured by the sender. Once exhausted, links become invalid.</li>
              <li><b>Revocation</b>: Senders maintain the unilateral right to pause, reissue, or revoke share links at any time from the dashboard.</li>
            </ul>
          </section>

          <section id="s6">
            <h2>6. AI Training and Mining Reservations</h2>
            <p>CyberShield strongly upholds creator sovereignty over artificial intelligence training and data harvesting:</p>
            <ul>
              <li>CyberShield does not use, license, or sell any user uploads or metadata to train generative AI models or machine learning algorithms.</li>
              <li>Each account can configure machine-readable AI reservation tags (IPTC assertion tags, and C2PA assertions on generated copies when C2PA signing succeeds) in their Profile settings to explicitly signal opt-out preferences across automated scrapers and web crawlers. Original-only deliveries do not add these tags.</li>
            </ul>
          </section>

          <section id="s7">
            <h2>7. Acceptable Use Policy</h2>
            <p>You agree not to use CyberShield to store, distribute, or trace:</p>
            <ul>
              <li>Unlawful, defamatory, harassing, sexually explicit, abusive, or infringing material.</li>
              <li>Malicious code, spyware, viruses, or assets intended to disrupt service availability.</li>
              <li>Any content for which you do not hold valid legal rights and distribution permissions.</li>
            </ul>
          </section>

          <section id="s8">
            <h2>8. Limitations of Liability and Academic Notice</h2>
            <div className="callout">
              CyberShield is developed as an advanced development build demonstrating encrypted asset vaults and forensic steganography. While built to production-grade security and cryptographic specifications, services are provided on an &ldquo;as is&rdquo; and &ldquo;as available&rdquo; basis without warranties of uninterrupted uptime.
            </div>
            <p>
              While multi-layer forensics are designed to survive heavy cropping and recompression, severe adversarial tampering (such as heavy diffusion inpainting, extreme generative re-synthesis, or geometric distortion) may impact watermark recovery rates.
            </p>
          </section>

          <section id="s9">
            <h2>9. Contact and Updates</h2>
            <p>
              These terms may be updated periodically to reflect architectural changes or legal requirements. Continued use of CyberShield following revisions constitutes acceptance of the modified terms.
            </p>
            <p>
              Questions regarding these terms may be directed to your system administrator at{" "}
              <a href="mailto:support@mail.theconsortia.tech">support@mail.theconsortia.tech</a>.
            </p>
          </section>
        </article>
      </div>
    </SoloShell>
  );
}
