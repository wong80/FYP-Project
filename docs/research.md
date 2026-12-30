# Research

The notebooks in `research/notebooks` compared six ways to forecast the power of the chiller. They are the record of the final-year project and stay as they were. New experiments belong in a new notebook, or in `tools/evidence` when their result decides something.

## The notebooks

| Notebook | Question |
|---|---|
| Exploratory Data Analysis | What does the data look like? |
| Missing Data Imputation | How can gaps be filled? |
| Feature Selection Engineering | Which inputs help? |
| SARIMA | How good is a classic time series model? |
| XGBoost | How good are boosted trees? |
| LSTM | How good is a neural network? |
| MLJAR_AutoML_Improved | How good is an automatic search? |
| Final Comparison | Which one wins? |

## Their results

| Model | MSE | MAE (kW) | R² |
|---|---|---|---|
| LSTM, improved | 2,847 | 26.5 | 0.942 |
| LSTM | 4,649 | 41.3 | 0.892 |
| MLJAR | 6,045 | 43.7 | 0.876 |
| XGBoost | 8,262 | 45.6 | 0.830 |
| Seasonal naive | 16,506 | 66.3 | 0.659 |
| SARIMA | 20,838 | 91.8 | 0.572 |

These numbers can't be compared with [the evidence of the service](evidence.md), which uses other test periods and always forecasts one hour ahead.

## Read this before you quote them

1. **The comparison isn't equal.** The LSTM knows the hours right before each forecast. SARIMA forecasts six weeks ahead from one point.
2. **The test data influenced the training.** XGBoost and the LSTM stopped training when the error on the test set was lowest, so their errors are too low.
3. **The seasonal naive forecast knows the future.** It repeats the last day of the test period for every day of that period.
4. **The folds are longer than intended.** `test_size=14*24*3` fits a reading every 20 minutes. The data is hourly, so each fold is 42 days instead of 14.
5. **Some formulas are wrong.** The final comparison swaps the arguments of `r2_score` for the LSTM. The LSTM notebook calls `np.sqrt` with two arguments, and some lines labelled MSE print its square root.
6. **MLJAR shuffled the hours.** With its default settings it validates on hours between those it learned from, which makes a time series look easier than it is. It also stopped after five minutes, so another computer gets another result.
7. **The Ljung-Box test was read the wrong way round.** The SARIMA notebook finds a p-value of 0.000071 and concludes that nothing is left in the errors. Such a small value means that there still is a pattern.
8. **The imputation notebook can't run.** Its files `temp.csv` and `data.xlsx` are not in the repository.

The service avoids these points: it judges every model on the same later period, never uses that period for training, and repeats the comparison with one command.
