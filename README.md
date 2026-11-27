## Beatplan for ERPNext

Connects ERPNext (v15) to the [Beatplan](https://beatplan.app) field sales app: Android, iPhone and web, on your own Supabase.
Reps take orders and collections in the field; ERPNext gets them as Sales Orders and Payment Entries. Nobody re-types anything.

| Direction | ERPNext | Beatplan |
|---|---|---|
| ERPNext → Beatplan | Customers ticked **Beatplan dealer** (phone, area) | Dealer directory. Dealers your reps already added are linked, not duplicated. |
| ERPNext → Beatplan | Items ticked **Sell in Beatplan** (item code + pack) | Product list, switched on in every area |
| Beatplan → ERPNext | Approved orders (never ones still under review) | Sales Orders, grouped per Beatplan order, draft or submitted |
| Beatplan → ERPNext | Collections validated by accounts | Payment Entries (Receive), draft or submitted |
| ERPNext → Beatplan | Submitted Sales Invoice numbers | Shown on the order in the reps' app |

### Setup (about 10 minutes)

```bash
bench get-app https://github.com/beatplan1/beatplan-erpnext --branch version-15
bench --site your.site install-app beatplan_erpnext
```

1. Open **Beatplan Settings**. Paste your Supabase project URL and service role key, choose the Company (and optionally a Mode of Payment for collections). Click **Test connection**.
2. Tick **Beatplan dealer** on customers and **Sell in Beatplan** on items.
3. Click **Sync now**, then tick **Enable scheduled sync** (runs every 15 minutes).

Every run is written to **Beatplan Sync Log**, including anything skipped and why (for example, an order for an item that is not linked in ERPNext). Running it twice never creates duplicates: Sales Orders and Payment Entries carry the Beatplan reference as a unique field.

### Matching rules
* Order lines name the product as `Item Name (pack)`, as the Beatplan app writes them.
* Dealers are matched by name, ignoring case and extra spaces. Missing customers are created (can be switched off).
* Prices: the rep's Beatplan price if set; otherwise total ÷ quantity; otherwise your ERPNext price.
* The service key is stored encrypted on your ERPNext server only.

### Tested
End to end on ERPNext v15 against the real Beatplan database schema served through PostgREST, the API Supabase uses.

Requires a Beatplan installation. Live demo, no sign-up: https://demo.beatplan.app · Questions: hello@beatplan.app

### License
MIT
