"""RK Steel SalesIQ bot - Zoho Catalyst AppSail entry point.

AppSail runs this file as a normal web app and gives it a port in the
X_ZOHO_CATALYST_LISTEN_PORT environment variable. Every request is passed to
rk_steel_salesiq_bot.handler(), which holds all the bot logic.
Start command for AppSail:  python3 app.py
"""
import os

from flask import Flask, request

import rk_steel_salesiq_bot as bot

app = Flask(__name__)


@app.route("/", defaults={"path": ""}, methods=["GET", "POST", "HEAD"])
@app.route("/<path:path>", methods=["GET", "POST", "HEAD"])
def entry(path):
    return bot.handler(request)


if __name__ == "__main__":
    port = int(os.getenv("X_ZOHO_CATALYST_LISTEN_PORT", "9000"))
    bot.start_approval_poller()   # checks Books for newly approved quotes (WhatsApp notice with PDF)
    from waitress import serve  # production web server (pure Python)
    serve(app, host="0.0.0.0", port=port)
