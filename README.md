# US Markets commodity dashboard

A Streamlit app for checking US-listed commodity futures and other Yahoo Finance tickers. It
shows the latest available intraday price, latest daily close, latest reported daily trading
volume, 1-day/1-week/1-month/3-month/YTD returns, and price and volume charts with ranges up to
three years. Volume may be unavailable for some Yahoo Finance tickers. It also provides
selected-chart-range high/low values and context, broad market indicators, and recent related
headlines. The selected-range summary also shows the highest-volume session and its closing
price. For the selected market, it displays five years of daily price data and the period's
high/low values, saves the data to `data/price_history/<ticker>-5-year.csv`, and provides a CSV
download. The chart overlays closing price and daily trading volume.
Download a PDF containing the selected chart range's daily high/low/close, volume, returns, and
high/low context.

The dashboard refreshes its displayed data every 60 seconds. Actual quote timing depends on
Yahoo Finance availability and can be delayed. Use **Refresh data now** in the sidebar to clear
the cached prices and headlines immediately. Dollar-denominated prices include a `$` prefix.
The current Brent price is fetched from OilPriceAPI; Brent history and other market data remain
from Yahoo Finance. Set `OILPRICEAPI_TOKEN` in the app environment to enable the Brent API quote.
WTI's selected one-year high/low use EODHD daily WTI spot prices, while the chart and live quote
remain Yahoo Finance futures data. EODHD's spot observations may lag by up to a week. The app uses
EODHD's demo token for WTI by default; set `EODHD_API_TOKEN` to your own token for regular use.
For local PowerShell sessions, set it before starting Streamlit:

```powershell
$env:OILPRICEAPI_TOKEN = "<your OilPriceAPI token>"
$env:EODHD_API_TOKEN = "<your EODHD token>"
python -m streamlit run app.py
```

For deployment, add `OILPRICEAPI_TOKEN` and `EODHD_API_TOKEN` as environment variables in the
hosting service.

“Current price” is the latest quote from the configured data source; “Latest close” is the last
daily close.

Supported shortcuts include crude oil/WTI, Brent, natural gas, gold, silver, copper, platinum,
palladium, corn, soybeans, and wheat. Enter another Yahoo Finance ticker in the custom field to
look up other assets.

## Run

```powershell
cd "C:\Users\Panchal\Desktop\Python\USMarket"
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Yahoo Finance data can be delayed, incomplete, or unavailable. Market indicators and headlines
provide context, not verified causal attribution or investment advice.



Deploay here

<!-- https://usmarket-als2.onrender.com/ -->

<!-- 80ZF6ZS0SZQEQWUH -->