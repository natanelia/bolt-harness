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

  /* The empty terminal skips clap. Group its entry, selection summary,
     editor and synchronous stdio. Include the common Rust formatting and
     allocation helpers that would otherwise fault in distant code pages. */
  .bolt_interactive ALIGN(64) : {
    *(.text.main)
    *(.text.*2bh4main* .text.*2bh7run_cli* .text.*2bh4chat3run* .text.*2bh4chat*7Session4show*)
    *(.text.*2bh6addons*7Options3pin* .text.*2bh6addons*7Options4load*
      .text.*2bh6addons*7Options4read*)
    *(.text.*2bh6source9selection*7summary* .text.*2bh2ui9printable* .text.*2bh6policy4read*)
    *(.text.*9bolt_core8terminal* .text.*9bolt_core6editor*)
    *(.text.*13unicode_width* .text.*20unicode_segmentation* .text.*4core3str4iter5Chars*)
    *(.text.*11signal_hook* .text.*20signal_hook_registry* .text.*3std4sync4once*
      .text.*3std4sync9once_lock* .text.*3std3sys4sync4once*)
    *(.text.*3std2io5stdio* .text.*3std3env* .text.*3std3sys3env* .text.*3std2rt*
      .text.*3std3sys3pal4unix14stack_overflow* .text.*3std3sys9backtrace*short_backtrace*)
    *(.text.*5alloc7raw_vec*11RawVecInner* .text.*5alloc5boxed14box_new* .text.*5alloc3fmt*
      .text.*5alloc6string*6String15from_utf8_lossy* .text.*5alloc6string*6String*3fmt*)
    *(.text.*4core3fmt*7Display3fmt* .text.*4core3fmt*9Formatter* .text.*4core3fmt5write*
      .text.*4core3str8converts* .text.*4core5slice6memchr* .text.*4core3str5lossy*)
  }

  /* Keep argument parsing together for subcommands and explicit grants. */
  .bolt_arguments ALIGN(64) : {
    *(.text.*12clap_builder6derive* .text.*12clap_builder6parser* .text.*12clap_builder7builder*)
    *(.text.*12clap_builder* .text.*8clap_lex* .text.*8anstream* .text.*6strsim*)
  }

  /* From a local selection to a checked preview. Put general source and
     stream helpers after the more specific startup and parser matches. */
  .bolt_inspect ALIGN(64) : {
    *(.text.*2bh4chat6checks* .text.*2bh4chat5split* .text.*2bh4chat6Action*
      .text.*2bh*9Selection* .text.*2bh6addons*7Options* .text.*2bh6policy*
      .text.*2bh6source*5Stamp* .text.*2bh7runtime5field*)
    *(.text.*2bh4chat*7Session* .text.*2bh2ui*2Ui4emit* .text.*2bh2ui*2Ui4chat*
      .text.*2bh2ui*2Ui6report* .text.*2bh2ui*2Ui6output* .text.*2bh2ui*finish_chat*)
    *(.text.*2bh4sink*)
    *(.text.*2bh6source4scan* .text.*2bh6source9selection* .text.*2bh6source4glob*
      .text.*2bh6source*leaf* .text.*2bh6source4root* .text.*2bh6source5stamp*
      .text.*2bh6source*valid_path* .text.*2bh6source*checked_read*
      .text.*2bh6source*component_ok*)
    *(.text.*2bh7runtime8pressure* .text.*2bh7runtime*5Clock* .text.*2bh7runtime*6Limits*)
    *(.text.*9bolt_core10disclosure* .text.*9bolt_core7problem* .text.*14cap_primitives*
      .text.*7cap_std* .text.*4sha2* .text.*6memchr* .text.*10std_detect* .text.*8simdutf8*)
    *(.text.*3std4sync4mpmc* .text.*3std4sync4mpsc* .text.*3std4path* .text.*3std3sys6thread*
      .text.*3std6thread* .text.*3std3sys2fs* .text.*3std2fs*)
    *(.text.*3std3sys12thread_local* .text.*3std3sys*4time* .text.*3std4time*
      .text.*3std3sys4path* .text.*3std3ffi* .text.*4core9core_arch*)
    *(.text.*5alloc7raw_vec* .text.*5alloc3vec*3Vech* .text.*5alloc3vec*6string*
      .text.*5alloc3vec14spec_from_elem* .text.*5alloc6string*12FromIterator* .text.*5alloc2io*
      .text.*4core4iter8adapters*3str* .text.*4core4iter8adapters4take* .text.*4core3str*)
    *(.text.*10serde_json5value8to_value* .text.*10serde_json5value3ser*
      .text.*10serde_json5value5index* .text.*4core3ptr9drop_glue*10serde_json5value5Value*
      .text.*5alloc11collections5btree*String*Value* .text.*4core3ptr9drop_glue*btree*)
  }
}
INSERT BEFORE .text;
