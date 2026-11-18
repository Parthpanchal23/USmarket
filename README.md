# US Markets commodity dashboard

A Streamlit app for checking US-listed commodity futures and other Yahoo Finance tickers. It
shows the latest available intraday price, latest daily close, 1-day/1-week/1-month/3-month/YTD
returns, and a price chart with ranges up to three years. It also provides three-month high/low
values and context, broad market indicators, and recent related headlines. Download three-month
or three-year daily high/low/close data, daily returns, and high/low context as multi-page PDFs.

The dashboard refreshes its displayed data every 60 seconds. Actual quote timing depends on
Yahoo Finance availability and can be delayed; dollar-denominated prices include a `$` prefix.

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
