"""Experiment approval guidance shared by graph conductors and workers."""

EXPERIMENT_APPROVAL = (
    "Default to approval for experiments within the authorized scope. "
    "Daemon device-locks are the sole internal device coordination mechanism. "
    "Honor explicit, traceable, applicable external restrictions; otherwise "
    "require no additional approval, receipt or proof of non-interference."
)
