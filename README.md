# rk-steel-bot

The RK Steel WhatsApp ordering bot. Customers, salespeople, admin and dispatch staff chat with it on WhatsApp (through Zoho SalesIQ). It reads orders, including from photos and files, and matches each line to an item in Zoho Books. It creates estimates and sales orders, raises CRM call-back tasks, and sends a delivery notice when an order is marked Delivered.

The bot runs on **Zoho Catalyst AppSail** (Python 3.13, Flask + waitress). It uses:
- **Zoho SalesIQ**: the Zobot webhook, which carries the WhatsApp chats;
- **Zoho Books**: items, estimates, sales orders and PDFs;
- **Zoho CRM**: call-back tasks, deals and the delivered-notice contacts;
- **OpenAI**: reading unclear order lines, photos and files.

## Files

| File | What it does |
|---|---|
| `app.py` | AppSail entry point. Starts waitress and passes every request to `rk_steel_salesiq_bot.handler()`. |
| `rk_steel_salesiq_bot.py` | Main bot: the SalesIQ webhook, chat flow, roles and menus, AI calls, estimate and order creation, call-backs, admin mail, the delivered notice and the debug endpoints. |
| `rk_items.py` | Local item index for matching. It reads sizes (inch and mm), uses the glossary, corrects spelling and ranks items. |
| `rk_catalogue.py` | Zoho Books access: item search and ranking, building the draft, and writing estimates and sales orders (including the staff-submitter token). |
| `rk_crm.py` | Zoho CRM: accounts, deals, call-back tasks and the delivered or dispatch contact updates. |
| `rk_portal.py` | Signed web portal: order list, search, PDF links and dispatch-status updates. |
| `rk_dispatch.py` | WhatsApp template sending for dispatch and delivered notices (CRM or Cloud API mode). |
| `rk_pricelist.py` | Admin price-list upload (.xlsx/.csv): preview, then apply to Books items. |
| `data/glossary.json` | Matching vocabulary: phrases, words, materials, brands, types, preferences and excluded test items. |
| `prompts/item_reader.md` | AI prompt for reading one unclear order line. It never sees prices. |
| `tests/` | Offline tests. Every Zoho, CRM and AI call is replaced with a fake. |

## Roles

The role comes from the sender's verified WhatsApp number:
- **customer**: anyone not in the lists below;
- **salesperson** and **admin**: from `SALES_ROSTER_JSON` or `RK_SALESPERSON_NUMBERS`;
- **dispatch / staff**: from `RK_STAFF_NUMBERS`.

Numbers in `ROLE_SWITCH_NUMBERS` can test another role. They send `ROLE ADMIN`, `ROLE SALES <name>`, `ROLE DISPATCH` or `ROLE CUSTOMER`, then `ROLE RESET` to go back.

Role lists are read at startup, so restart the AppSail after changing them.

## Setup for developers

```bash
git clone <repo-url> rk-steel-bot
cd rk-steel-bot
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
```

Use this virtual environment for the tests and for running the bot locally. Use `python -m pip`, because a plain `pip` command is often not on PATH on Windows.

Install the Catalyst CLI (`npm install -g zcatalyst-cli`), then run `catalyst login`. Ask the project owner to add you to the Catalyst project **rk-steel-ops**.

## Configuration

Every setting is an **environment variable**, set in the Catalyst console under AppSail → `rk-salesiq-bot` → Environment Variables. [.env.example](.env.example) lists the variable names.

- **Never commit real values**: no tokens, client secrets, OpenAI keys, `PORTAL_SECRET`, `DISPATCH_WEBHOOK_SECRET` or `DEBUG_TOKEN`.
- **Never commit business exports** such as item or price CSV/XLSX files. They are git-ignored.
- **Restart the AppSail after changing a variable.**

Key switches:
- `ZOHO_BOOKS_WRITE_ENABLED=true`: allow creating estimates and orders and updating items.
- `ZOHO_BOOKS_SUBMITTER_*`: token of the staff user who submits estimates for approval. Without it, estimates stay as drafts.
- `ZOHO_CRM_ENABLED`: turn on the CRM features, including call-back tasks. The CRM token needs the Tasks scope.
- `DELIVERED_WHATSAPP_NUMBERS` / `CRM_DELIVERED_CONTACT_IDS`: who receives the "order delivered" notice.
- `UNMAPPED_ITEMS_FIELD` (default `cf_item_unmapped`): the multi-line Quote field "Item Unmapped" (not on the PDF). On customer orders the bot lists there the items that are not in the item list. Set it empty to turn this off.
- `SALESIQ_WA_APP_ID` / `SALESIQ_WA_DEPARTMENT_ID`: turn on the "estimate approved" WhatsApp notice. It sends the SalesIQ template `estimate_approved_pdf` (change it with `SALESIQ_APPROVED_TEMPLATE`, or give `SALESIQ_APPROVED_TEMPLATE_ID`) with the estimate PDF to the customer and the salesperson on the estimate. The SalesIQ token needs the `SalesIQ.outbound.CREATE` scope. Books does not run workflow rules when a quote is approved through its approval step, so the running bot also checks Books every `APPROVED_POLL_MINUTES` (default 5; `0` turns it off) for quotes approved in the last `APPROVED_POLL_HOURS` (default 6). A Books workflow rule calling `/zoho/estimate/approved?key=<DISPATCH_WEBHOOK_SECRET>` is optional. The comment "Approval notice sent on WhatsApp" on the quote records the notice, so it is sent only once.

## Deploy

⚠️ This replaces the live bot that customers use. Run all tests first.

AppSail runs Linux and runs the code from this folder, so just before a deploy, install the **Linux** builds of the packages into it. Git ignores them, and `.catalystignore` keeps `.venv` out of the upload.

```bash
python -m pip install -r requirements.txt -t . --platform manylinux2014_x86_64 --python-version 3.13 --implementation cp --only-binary=:all: --upgrade
catalyst deploy --only appsail:rk-salesiq-bot
```

After the deploy, remove those packages, because they stop the tests from running on Windows. First run `git clean -ndX` and read the list it prints. Then run `git clean -fdX`. This also deletes `.venv` and any other git-ignored file, such as a local `.env`, so recreate `.venv` afterwards as described in Setup.

Check it afterwards with `GET /health`. It shows the startup report: item index size, glossary, which tokens are set, delivered recipients and so on.

## Tests

The tests run offline and need no keys:

```bash
python tests/test_items.py        # one test
for t in tests/test_*.py; do python "$t" || echo "FAILED $t"; done
```

Four tests use a real Zoho Books item export (`Item.csv`) as their first argument:
- `test_index.py`
- `test_note.py`
- `test_repro.py`
- `test_v3.py`

Get the file from the project owner, keep it outside the repository, and run for example `python tests/test_v3.py /path/to/Item.csv`.

## Endpoints (main)

| Path | Purpose |
|---|---|
| `/` (POST) | SalesIQ Zobot webhook |
| `/health` | Startup and config report (no secrets) |
| `/zoho/salesorder/delivered?key=...` | Books workflow webhook for "Delivered" |
| `/zoho/estimate/approved?key=...` | Books workflow webhook for "Estimate approved" |
| `/zoho/estimate/poll?key=...` | Check Books now for newly approved quotes and send their notices (GET or POST) |
| `/p/...`, `/pdf/...` | Signed order-portal and PDF links |
| `/debug/unmatched` | Recent order lines that matched no item (needs `DEBUG_TOKEN`) |

## Rules for changes

- Keep internal rates, purchase costs and negotiated prices out of every AI prompt that faces customers.
- Never create items in Books automatically for unmatched lines. A person decides.
- Run all tests before deploying.
