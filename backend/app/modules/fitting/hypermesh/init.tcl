# MatNexus for HyperMesh - loaded by extension.xml. Keep this file ASCII: HyperMesh reads it
# with the system encoding (CP949 on Korean Windows). The other files are sourced as UTF-8.
namespace eval ::MatNexus {
    variable home [file dirname [file normalize [info script]]]
}
source -encoding utf-8 [file join $::MatNexus::home core.tcl]
source -encoding utf-8 [file join $::MatNexus::home ui.tcl]
