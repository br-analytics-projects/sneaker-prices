// Google Apps Script: copies the latest prices from GitHub into this sheet.
// Tableau Public reads the sheet and refreshes itself daily.
const CSV_URL = "https://raw.githubusercontent.com/br-analytics-projects/sneaker-prices/main/data/latest_prices.csv";

function syncPrices() {
  // UrlFetchApp throws on a failed download, so the old rows stay in place
  const rows = Utilities.parseCsv(UrlFetchApp.fetch(CSV_URL).getContentText());
  const sheet = SpreadsheetApp.getActive().getSheetByName("prices");
  sheet.clearContents();
  sheet.getRange(1, 1, rows.length, rows[0].length).setValues(rows);
}
