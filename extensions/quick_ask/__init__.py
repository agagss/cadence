"""
extensions/quick_ask - ⚡ Quick Ask: select text anywhere, press "a" twice, and the LLM
explains it into the fitting .tex file of your output folder (extension.py; the keyboard
trigger and the selection reading are in listener.py).
"""
from extensions.quick_ask.extension import QuickAskExtension

EXTENSION = QuickAskExtension
