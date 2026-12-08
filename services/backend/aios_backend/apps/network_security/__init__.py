"""Network security: a skill that shows what on this computer talks to the internet, what
listens on the network and what has changed, and explains each finding with the local model.

Read-only and local (R1-R8 of the design brief; ADR 0018). It reads through
``aios_common.platforms`` (``network_reader``), keeps the last check and its findings in an
encrypted file of its own that backups leave out, and records only switching on and off and
deleting findings in the activity record, never a finding.
"""
