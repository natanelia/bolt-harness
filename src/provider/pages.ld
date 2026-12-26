/* Linux release builds. Keep functions used together on adjacent pages
   before the default .text wildcard runs. These hints match Rust v0 and
   legacy symbol components. Unmatched functions use ordinary .text.
   Do not KEEP dead code or give sections special segment permissions. */
SECTIONS {
  /* An explicit address overrides the linker's normal gap at the start
     of the executable segment. Honour 64 KiB Linux AArch64 pages too. */
  .bolt_network ALIGN(CONSTANT (MAXPAGESIZE)) : {
    *(.text.*7chatgpt* .text.*7bedrock* .text.*8provider5https*)
    *(.text.*6rustls* .text.*4ureq* .text.*10ureq_proto* .text.*6webpki*)
    *(.text.*4ring[0-9]* .text.*ring_core* .text.*rustls_pki_types*)
  }
  /* Generated decoders can otherwise split up frequently used code. */
  .bolt_decode ALIGN(64) : {
    *(.text.*11deserialize* .text.*10serde_core2de* .text.*10serde_json2de*
      .text.*9visit_map* .text.*11visit_bytes* .text.*9visit_seq* .text.*12visit_string*)
  }
  /* Local reads and searches do not start a model or a checker. */
  .bolt_tools ALIGN(64) : {
    *(.text.*2bh8provider* .text.*2bh3mcp* .text.*2bh4wire*)
    *(.text.*2bh6recipe* .text.*2bh5guest* .text.*2bh8contract*)
  }
  .bolt_task ALIGN(64) : {
    *(.text.*2bh5agent* .text.*2bh4edit* .text.*2bh10obligation* .text.*2bh8guidance*)
    *(.text.*2bh5store*)
  }
}
INSERT BEFORE .text;
