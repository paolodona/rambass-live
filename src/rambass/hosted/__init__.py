"""live.rambass.com, the hosted band site. The contract is docs/hosted.md.

Nothing outside this package imports it, and it never imports librosa, demucs, pedalboard
or faster-whisper: those are jobs for the worker on the PC.
"""
