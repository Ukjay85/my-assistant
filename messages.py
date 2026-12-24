"""Saved messages, and links that hand a message to the Claude app or the email program."""
import urllib.parse

LONGEST = 2000  # Windows may cut or refuse longer links

STARTERS = [
    {"name": "Is it in stock?", "text": "Hello,\n\nIs {product} in stock, and how soon could it ship?\n\n{link}\n\nThank you!"},
    {"name": "Shipping cost", "text": "Hello,\n\nI'm interested in {product}, listed at {price}. How much would shipping "
                                      "be to my zip code, [zip code]?\n\n{link}\n\nThank you!"},
    {"name": "Custom size or bulk", "text": "Hello,\n\nCould I get {product} in this size: [size]? I would need "
                                            "[how many]. Do you have a lower price for that many?\n\n{link}\n\nThank you!"},
]


def fill(text, about):
    """Put the product's details into a saved message. Without a product, leave a gap to type in."""
    for word in ("product", "price", "link", "shop"):
        value = (about or {}).get(word) or f"[{word}]"
        text = text.replace("{" + word + "}", value)
    return text


def request(note, about):
    """What to ask Claude."""
    lines = ["Please write a short, friendly, clear message for me to send. Keep to the facts I give you, "
             "and leave a [gap] for anything missing. Reply with only the message.", "", "My rough note:", note]
    if about:
        lines += ["", "It is about this product:"]
        lines += [f"{word.capitalize()}: {about[word]}" for word in ("product", "price", "shop", "link") if about.get(word)]
    return "\n".join(lines)


def claude_link(text):
    """A link that opens a new Claude chat with the text typed in, or None when it is too long."""
    link = "claude://claude.ai/new?q=" + urllib.parse.quote(text, safe="")
    return link if len(link) <= LONGEST else None


def email_link(subject, text):
    link = "mailto:?subject=" + urllib.parse.quote(subject, safe="") + "&body=" + urllib.parse.quote(
        text.replace("\n", "\r\n"), safe="")
    return link if len(link) <= LONGEST else None
