ENTRY(conversation_entry)
SECTIONS {
 . = 0x4567d800;
 .text : { *(.text.host_entry) *(.text.at_entry) *(.text*) *(.rodata*) }
 .forbidden : { *(.data*) *(.bss*) *(COMMON) }
 ASSERT(SIZEOF(.forbidden)==0,"No mutable static storage")
 ASSERT(. <= 0x45680000,"Resident loader exceeds verified slot")
 /DISCARD/ : { *(.comment) *(.ARM.attributes) *(.ARM.exidx*) }
}
