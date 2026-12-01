ENTRY(conversation_entry)
SECTIONS {
  . = 0x4567c600;
  .text : { *(.text.entry) *(.text*) *(.rodata*) }
  .forbidden : { *(.data*) *(.bss*) *(COMMON) }
  ASSERT(SIZEOF(.forbidden) == 0, "All mutable conversation state must be owned by Book")
  /DISCARD/ : { *(.comment) *(.ARM.attributes) *(.ARM.exidx*) }
}
