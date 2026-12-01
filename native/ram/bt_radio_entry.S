.syntax unified
.cpu arm926ej-s
.arm
.global bt_radio_entry
.type bt_radio_entry,%function
bt_radio_entry:
 ldr r0, =bt_radio_main
 bx r0
.size bt_radio_entry,.-bt_radio_entry
