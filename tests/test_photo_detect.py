"""A WhatsApp photo is read by the bot whatever way SalesIQ labels it (MIME type, bare 'image', or only a file name),
and a download sent as a generic file type is accepted only when the bytes really are an image."""
import os, sys
D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, D)
sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.update(OPENAI_API_KEY="k")
import logging; logging.disable(logging.CRITICAL)
import rk_steel_salesiq_bot as b

img = b.is_image_attachment
assert img({"type": "image/jpeg"}) and img({"type": "image"}) and img({"type": "photo"})
assert img({"type": "file", "name": "IMG-20261208.JPG"}) and img({"name": "list.png"})
assert not img({"type": "application/pdf", "name": "list.pdf"}) and not img({"name": "items.xlsx"})
print("OK image detection")

assert b._sniff_image(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
assert b._sniff_image(b"\x89PNG\r\n\x1a\n") == "image/png"
assert b._sniff_image(b"%PDF-1.4") == ""
print("OK byte sniffing")

# A photo labelled only 'image' now starts the photo-reading job instead of going to the team.
started = []
b.start_photo_job = lambda state, photo, text, rid: started.append(photo)
b.ai_enabled = lambda: True
st = b.new_state("c9", "customer", "+919811111111")
payload = {"handler": "message", "visitor": {"channel": "whatsapp", "channel_id": "+919811111111", "id": "c9"},
           "message": {"type": "image", "image": {"type": "image", "url": "https://x/1", "name": "a"}}}
r = b.process(payload, st)
assert started and r.get("action") != "forward", r
print("OK photo labelled 'image' is read by the bot")
print("ALL OK")
