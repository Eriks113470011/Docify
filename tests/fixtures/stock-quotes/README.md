# Generated stock-quote regression fixture

These five CSV files contain fabricated symbols, dates and prices. They were generated deterministically for tests and contain no uploaded records. AAA, CCC, DDD and EEE have 101 rows each; BBB has 102. There are 506 distinct `(ticker, date)` identities in total.

The fixture tests the requested workload shape: repeated symbols, shared dates, zero-write replay, and a one-quote partial update. These values are not market data or a new research benchmark. User-supplied input files are excluded from this branch.
