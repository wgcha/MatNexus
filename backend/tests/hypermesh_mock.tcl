# HyperMesh 흉내 - 플러그인이 부르는 명령만. 가져오기는 파일에서 재료 · 곡선 번호를 읽는다.

# HyperMesh 의 Tcl 은 8.5.9 다. 시험은 8.6 에서 돌므로, 8.6 에서 생긴 명령을 플러그인
# 이름공간에서만 막는다(8.6 의 http 꾸러미는 그것들을 쓴다).
namespace eval ::MatNexus {
    foreach name {try lmap throw tailcall coroutine yield yieldto zlib} {
        proc $name args "error {invalid command name \"$name\" (Tcl 8.5)}"
    }
    proc close {channel} {::close $channel}
    proc string {what args} {
        if {$what eq "cat"} {error "unknown subcommand \"cat\" (Tcl 8.5)"}
        return [uplevel 1 [list ::string $what {*}$args]]
    }
    proc dict {what args} {
        if {$what eq "map"} {error "unknown subcommand \"map\" (Tcl 8.5)"}
        return [uplevel 1 [list ::dict $what {*}$args]]
    }
    unset name
}

namespace eval ::hm {
    variable profile {OptiStruct {}}
    variable mats {}
    variable curves {}
    variable names {}
    variable calls {}
    variable broken 0
    variable marked {}
    variable meta {}
    variable forget 0
}
proc hm_info {args} {return mock}
proc hm_framework {what} {return $::hm::profile}
proc hm_entitylist {type what} {
    switch -- $type {mats {return $::hm::mats} curves {return $::hm::curves}}
    error "unknown entity type $type"
}
proc hm_entityinfo {what type name flag} {return [expr {$name in [dict values $::hm::names]}]}
proc *createstringarray {count args} {
    if {$count != [llength $args]} {error "string array count"}
}
proc *feinputwithdata2 {reader path args} {
    set in [open $path rb]
    set data [read $in]
    close $in
    lappend ::hm::calls [list $reader $data]
    if {$::hm::broken} return
    # 진짜는 Radioss 버전을 `/BEGIN` 에서 읽고, 없으면 거절한다(2026-12-28 사내 실측).
    if {[string match #radioss* $reader]
            && ![regexp -line {\A#RADIOSS STARTER\n/BEGIN\n.{4,80}\n {6}20\d\d {9}0$} $data]} {
        error "The file is not a correct Radioss Block File (file version = 0)"
    }
    foreach {all id} [regexp -all -inline -line {^(?:MAT\d\*\s+|/MAT/\w+/)(\d+)} $data] {lappend ::hm::mats $id}
    foreach {all id} [regexp -all -inline -line {^(?:TABLES1\*|/FUNCT/)(\d+)} $data] {lappend ::hm::curves $id}
}
proc *createmark {type mark args} {set ::hm::marked $args}
proc *clearmark {type mark} {set ::hm::marked {}}
proc *metadatamarkstring {type mark name value} {
    if {$::hm::forget} return
    foreach id $::hm::marked {dict set ::hm::meta $id $name $value}
}
proc hm_getvalue {type id what} {
    set id [string range $id 3 end]
    lassign [split $what =] kind name
    if {$kind eq "metadata_value"} {return [dict get $::hm::meta $id $name]}
    return [expr {[dict exists $::hm::names $id] ? [dict get $::hm::names $id] : ""}]
}
proc *setvalue {type id name} {
    dict set ::hm::names [string range $id 3 end] [string range $name 5 end]
}
