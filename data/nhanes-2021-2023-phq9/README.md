# CDC NHANES PHQ-9 dataset

- Source: CDC/NCHS, NHANES August 2021-August 2023, Mental Health - Depression Screener (`DPQ_L`).
- Original data file: [DPQ_L.XPT](https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2021/DataFiles/DPQ_L.xpt)
- Official codebook: [DPQ_L documentation](https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2021/DataFiles/DPQ_L.htm)
- Data user agreement: [NCHS Data User Agreement](https://www.cdc.gov/nchs/policy/data-user-agreement.html)
- SHA-256: `25605A02685035FE997477B31A0991CCA2776B0F72F24A8E61AC5B018456304B`
- NARA's manually curated phrase mapping: [symptom-keyword-lexicon.json](../../frontend/public/data/symptom-keyword-lexicon.json), matched by [symptom-keyword-matcher.js](../../frontend/public/data/symptom-keyword-matcher.js)

The original XPT file is kept unchanged. The codebook describes 6,337 records and a nine-item PHQ-9 symptom screener for adults 18 and older. It includes `DPQ010` (little interest or pleasure in doing things; anhedonia), the other eight symptom items (`DPQ020` through `DPQ090`), and `DPQ100` (functional impact). Symptom responses 0-3 correspond to increasing frequency; 7 and 9 are refused/don't know codes, not valid symptom scores.

This is de-identified survey data collected in the United States, not Indonesian clinical data and not a diagnostic dataset. Per the NCHS agreement, use it for statistical analysis or reporting only; do not attempt to identify participants or link it to individually identifiable data. The XPT file is a research reference and is not used to train or calibrate NARA's scoring.

The linked JSON is a separate, manually curated phrase lexicon. It connects example Indonesian/English phrases to PHQ-9 item concepts and related NARA question IDs for conversational context only. These phrases do not come from NHANES respondents, are not validated clinical keywords, and must not affect screening scores or be treated as a diagnosis.

`DPQ090` is not included in the phrase matcher because it needs a dedicated safety-response flow; `DPQ100` measures functional impact rather than a symptom.
