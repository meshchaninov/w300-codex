ENTRY(conversation_entry)
SECTIONS {
 . = 0x4567d800;
 .text : { *(.text.voice_entry) *(.text.at_entry) *(.text*) *(.rodata*) }
 .forbidden : { *(.data*) *(.bss*) *(COMMON) }
 ASSERT(SIZEOF(.forbidden)==0,"No mutable static storage")
 ASSERT(. <= 0x45680000,"Voice code exceeds verified spare space")
 /DISCARD/ : { *(.comment) *(.ARM.attributes) *(.ARM.exidx*) }
}
