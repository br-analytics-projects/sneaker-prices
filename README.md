# Sneaker prices

Updates the market value of my sneaker collection every week and feeds my
[Tableau dashboards](https://public.tableau.com/app/profile/bernice.ramirez/viz/WhatShouldIWearToday/ExploreMyCollection).
The dashboards originally used a one-time price snapshot from March 4, 2023.

## How it works

1. GitHub Actions runs `refresh_prices.py` every Monday.
2. The script looks up each pair by style number, finds my size, and saves the lowest ask.
   If three or fewer are listed, it uses the last sale when there is a recent one.
3. `sheet_sync.gs` copies `data/tableau_feed.csv` into a Google Sheet, which Tableau Public reads.
   Its `Last Refreshed` column is the date the prices were pulled, and the dashboards show it.

## Choices I made

- **Exact style number only.** Search results are ranked by popularity, so the first result can be the wrong shoe.
- **A failed lookup keeps the old price and its old date.** Every value carries a `priced_on` date.
- **No price in my size?** It tries 6.5, then 7, then women's 8. If those are missing too, it uses the median ask across other sizes. `price_basis` says which was used.
- **Moves over 60% are flagged** in the `status` column for a manual look.
- **If fewer than half the pairs are priced, nothing is saved.**

## Limits

- Prices are asks, which tend to run higher than completed sales. Treat them as estimates.
- `retail_price` is the original retail price, not what I paid. `tableau_feed.csv` calls it `Purchase Price` because the dashboards look for that name.
- The 2023 values were collected differently, so a change since 2023 is not a clean measure of gain or loss.
- A pair with no size in `collection.csv` gets the average across all sizes. See `price_basis`.

## Run it

    pip install -r requirements.txt pytest
    python -m pytest
    export KICKSDB_API_KEY="your key"
    python refresh_prices.py

Sizes: enter the size on the box, such as `7`, `6.5Y` or `8.5W`.

Data: StockX prices supplied by [Packet](https://pckt.sh), from the team behind KicksDB.
The key goes in `KICKSDB_API_KEY`. Not affiliated with either company.
Built with help from Claude.
