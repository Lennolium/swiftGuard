//! Fuzz peer frame parsing.

#![no_main]

use libfuzzer_sys::fuzz_target;

fuzz_target!(|data: &[u8]| swiftguardhelper::fuzzing::frame(data));
