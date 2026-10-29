"""Tk user interface. The Tk matplotlib backend must be selected before pyplot
is imported anywhere in the UI."""
import matplotlib

matplotlib.use("TkAgg")
