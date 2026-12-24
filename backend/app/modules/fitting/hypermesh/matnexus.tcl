# Opens the window without registering the extension: File > Run > Tcl/Tk Script. ASCII only.
source [file join [file dirname [file normalize [info script]]] init.tcl]
::MatNexus::launch
