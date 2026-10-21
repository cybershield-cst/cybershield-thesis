"""Read the EXIF and XMP of an uploaded (untrusted) image for the trace view.

XMP is read with targeted regular expressions for the fields we care about, not
an XML parser: Python's stdlib XML parsers expand entities, so a crafted file
could exhaust memory ("billion laughs"). Everything returned is length-capped.
"""
import html
import re

from PIL import ExifTags, Image

MAX_VALUE = 300
# EXIF tags worth showing (the rest are camera internals)
EXIF_FIELDS = {
    0x013B: "Artist", 0x8298: "Copyright", 0x010F: "Camera make", 0x0110: "Camera model",
    0x0131: "Software", 0x0132: "Date/time", 0x010E: "Description",
}
# GPS EXIF tags (GPS_IFD)
GPS_IFD = 0x8825
# camera specific EXIF tags (EXIF_IFD)
EXIF_IFD = 0x8769


def _clip(v, limit: int = MAX_VALUE) -> str:
    """Convert bytes to string and decode utf-8 with replace in case of malformed data, remove null bytes and leading/trailing spaces, cut if too long and add ellipsis"""
    s = v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)
    s = s.strip("\x00 ").strip()
    return s if len(s) <= limit else s[:limit] + "…"

def read_exif(img: Image.Image) -> dict:
    """Read EXIF data from an image and return it in a dictionary, including fields, GPS presence, tag count, and other tags."""
    exif = img.getexif()
    # Get EXIF fields worth showing from EXIF_FIELDS
    fields = {label: _clip(exif[tag]) for tag, label in EXIF_FIELDS.items() if tag in exif and exif[tag]}
    try:
        # Get the camera specific EXIF tags (EXIF_IFD)
        sub = exif.get_ifd(EXIF_IFD)
        # If DateTimeOriginal is present and not already in fields, add it
        if 0x9003 in sub and "Date/time" not in fields:  # DateTimeOriginal
            fields["Date/time"] = _clip(sub[0x9003])
    except Exception:
        pass
    try:
        # Get the GPS tags (GPS_IFD)
        gps = exif.get_ifd(GPS_IFD)
    except Exception:
        gps = {}
    return {
        "present": bool(len(exif)),
        "fields": fields,
        # The point for photographers: does this copy reveal where it was taken?
        "gps": bool(gps),
        "tag_count": len(exif),
        # Return the first 20 "other" tags, excluding the ones we already handled
        "other_tags": sorted({ExifTags.TAGS.get(t, hex(t)) for t in exif if t not in EXIF_FIELDS and t not in (GPS_IFD, EXIF_IFD)})[:20],
    }


def _raw_xmp(img: Image.Image) -> str | None:
    """Extract raw XMP data from an image."""
    raw = img.info.get("xmp") or img.info.get("XML:com.adobe.xmp")
    # Some tools (like older dcraw) store XMP in tag 700
    if raw is None and hasattr(img, "tag_v2"):
        raw = img.tag_v2.get(700)
    if raw is None:
        return None
    # Decode as UTF-8 with replace in case of malformed data
    return raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)


def credit_blocks(img: Image.Image) -> tuple[bytes | None, bytes | None]:
    """Return (XMP packet, EXIF block holding only Artist and Copyright) of an image, to keep
    on a server-side copy so the credit embedded in the upload can still be read later
    (delivery.inherit_credit). The EXIF block deliberately leaves out GPS and camera tags."""
    raw = _raw_xmp(img)
    src = img.getexif()
    # Create a new EXIF block
    exif = Image.Exif()
    # Copy only Artist and Copyright tags to the new EXIF block
    # Artist (0x013B), Copyright (0x8298) are the only tags we care about
    for tag in (0x013B, 0x8298):
        if src.get(tag):
            exif[tag] = src[tag]
    return (raw.encode() if raw else None), (exif.tobytes() if len(exif) else None)
 

def _attr_or_elem(xmp: str, name: str, limit: int = MAX_VALUE) -> str | None:
    """Extract value of `name` as an attribute (name="v") or a simple/Alt/Seq element from XMP data."""
    # Extract the value of the element, handling simple, Alt, and Seq elements - match as an attribute: <name="value">
    m = re.search(rf'{re.escape(name)}="([^"]{{0,2000}})"', xmp)
    if m:
        return _clip(html.unescape(m.group(1)), limit)
    # Try to find the element as a simple/Alt/Seq element: <name>value</name>
    m = re.search(rf"<{re.escape(name)}\b[^>]*>(.{{0,4000}}?)</{re.escape(name)}>", xmp, re.S)
    if not m:
        return None
    # Extract the value of the element, handling simple, Alt, and Seq elements
    inner = m.group(1)
    # Try to find an rdf:li element, which is common in XMP for lists of values
    li = re.search(r"<rdf:li\b[^>]*>(.*?)</rdf:li>", inner, re.S)
    # If an rdf:li element is found, extract its value, otherwise remove all XML tags and join the text
    text = li.group(1) if li else re.sub(r"<[^>]+>", " ", inner)
    text = " ".join(html.unescape(text).split())
    return _clip(text, limit) if text else None


XMP_FIELDS = {
    "Creator": "dc:creator",
    "Rights": "dc:rights",
    "Credit": "photoshop:Credit",
    "Web statement": "xmpRights:WebStatement",
    "Creator website": "Iptc4xmpCore:CiUrlWork",
    "Data mining": "plus:DataMining",
    "TDM reservation": "tdm:reservation",
    "Rights marked": "xmpRights:Marked",
}


def read_xmp(img: Image.Image, limit: int = MAX_VALUE) -> dict:
    """Read XMP data from an image and return it in a dictionary, including fields, AI opt-out status, and other tags. `limit` caps each value (display); pass a large one to preserve text in full."""
    xmp = _raw_xmp(img)
    if not xmp:
        return {"present": False, "fields": {}, "ai_opt_out": False}
    #bound the regex work to prevent memory exhaustion
    xmp = xmp[:200_000]  
    # Get XMP fields worth showing from XMP_FIELDS
    fields = {label: v for label, key in XMP_FIELDS.items() if (v := _attr_or_elem(xmp, key, limit))}
    # If "Data mining" is in fields, show the IPTC vocabulary term, not the full URI
    if "Data mining" in fields:
        fields["Data mining"] = fields["Data mining"].rsplit("/", 1)[-1]
    # Check if the image is opted out of AI data mining
    opt_out = fields.get("Data mining", "").startswith("DMI-PROHIBITED") or fields.get("TDM reservation") == "1"
    # Return the extracted XMP data
    return {"present": True, "fields": fields, "ai_opt_out": opt_out}
