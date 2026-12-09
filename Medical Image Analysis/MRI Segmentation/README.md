# Setup
To download the required dependencies, run `pip install -e .` from the root directory of this project.

# Data
The dataset can be acquired by following the instructions [here](https://www.synapse.org/Synapse:syn53708249/wiki/627759) and selecting the BraTS-GLI set.

Once downloaded the data must be preprocessed:
1. Move the data to `data/training_data1_v2` and `data/training_data_additional`.
2. Run:
```
python scripts/prepare_data.py --input-dir data/training_data1_v2 --output-dir data/processed/training_data
python scripts/prepare_data.py --input-dir data/training_data_additional --output-dir data/processed/val_test_data
```

# Configuring the model
Configuration settings can be found in `configs/default.yaml`.

# Running the model
To run the model, use:
```
python scripts/train.py
```
(To see flags available for resuming/forking a checkpoint, as well as setting the number of epochs, use `python scripts/train.py --help`).

# Viewing results
From the top of `03_results.ipynb`, run every cell until you reach the cells with `eval_all` and `eval_random`.
- `eval_all` calculates Dice scores for the entire val/test set
- `eval_random` selects a random sample from the val/test set and generates a gifs for every MRI, the mask, and the prediction for that sample.
  - The next two cells after the `eval_random` cell must be run to view the gifs (or you can view them in `outputs/predictions/BraTS-GLI-xxxxx-xxx`).