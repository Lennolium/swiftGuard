//! Fuzz privileged worker report decoding.

#![no_main]

use libfuzzer_sys::fuzz_target;

fuzz_target!(|data: &[u8]| swiftguardhelper::fuzzing::worker_report(data));
