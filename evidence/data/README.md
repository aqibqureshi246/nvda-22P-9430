# Downloadable NVDA snapshots

These are normalized copies of the two DVC snapshots, provided directly so a reviewer can download or inspect the data without DVC or the original all-ticker CSV.

| Snapshot | Rows | Date range |
| --- | ---: | --- |
| [Initial chronological prefix](nvda-initial.csv) | 944 | 2013-02-08 to 2016-11-04 |
| [Expanded development history](nvda.csv) | 1,259 | 2013-02-08 to 2018-02-07 |

The CSV contains date, open, high, low, close and volume for NVDA. The input file's SHA-256 and the two CSV hashes are recorded in [data-lineage.json](../data-lineage.json). DVC restores the same files using the packaged objects. This history comes from the supplied development CSV. Private replay bars and outcomes are held separately.
