# StockSnap
Snap a purchase invoice, check the details, and update inventory. Built with Python and Streamlit.

## Features
AI invoice reading, review before saving, HSN code, purchase date, search and supplier filter,
delete a mistaken purchase, Excel download, backup and restore, password sign-in.

## Step 1: Create the GitHub repository
1. Sign in at github.com and click **New repository**. Name it `stocksnap`.
2. Tick **Add a README file** and create it.

## Step 2: Add the files
Click **Add file > Upload files** and upload `app.py`, `db.py`, `invoice_reader.py`,
`excel_export.py`, `requirements.txt` and `README.md`. Click **Commit changes**.
Keep all of them in the top level of the repository.

Then click **Add file > Create new file**, name it `.gitignore` and paste:

    .streamlit/secrets.toml
    stocksnap.db
    __pycache__/
    *.xlsx
    StockSnap_Backup_*.json

## Step 3: Get a Gemini API key
Sign in to Google AI Studio (aistudio.google.com) and create an API key.
Check the current free limits and terms there. On the free tier, Google may use what you send
to improve its products, so test with made-up invoices. Do not upload private business invoices
unless you accept the terms.

**Never put the key or your password in any file on GitHub.**

## Step 4: Deploy
1. Go to share.streamlit.io and sign in with GitHub.
2. Create an app from your repository: branch `main`, main file `app.py`.
3. Open **Advanced settings** and paste into **Secrets**, using your own values:

       APP_PASSWORD = "choose-a-long-unique-password"
       GEMINI_API_KEY = "paste-your-key-here"
       GEMINI_MODEL = "gemini-3.8-flash"
       DAILY_SCAN_LIMIT = 20

4. Click **Deploy** and open the app link on your phone.

If you see "Model not available", change `GEMINI_MODEL` to a Flash model listed as available
to your key in Google AI Studio.

## Step 5: Test with made-up data
- [ ] Wrong password is refused.
- [ ] A clear invoice with two or more items fills in correctly. Compare every value.
- [ ] Missing values are flagged; leading zeros in codes remain.
- [ ] Confirm & Add updates Inventory.
- [ ] Delete removes only that purchase; Cancel changes nothing.
- [ ] Excel opens and has the Inventory and Purchases sheets.
- [ ] Download a backup, then restore it.

## Limitations
- Data is kept in a local SQLite file. On Streamlit Community Cloud it can be lost on restart or
  redeploy. Back up after every change. For real business use, move to a hosted database.
- This is a single shared inventory for one business. Everyone with the password sees and can
  change it.
- The password lock and daily scan limit are basic and can reset when the app restarts.
- Sales are not recorded, so quantities show total purchases, not current shelf stock.
  (The Excel column "Current Quantity" has the same meaning.)
- Items are matched by item code. If two suppliers use one code for different products,
  enter distinct codes.
- Purchase price is read as the printed unit rate. Check whether it includes GST or discounts.
- AI can misread values. Always review before saving.
