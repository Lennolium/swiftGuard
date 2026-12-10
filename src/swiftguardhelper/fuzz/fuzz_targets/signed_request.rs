//! Fuzz the production signed-request envelope.

#![no_main]

use libfuzzer_sys::fuzz_target;

fuzz_target!(|data: &[u8]| swiftguardhelper::fuzzing::signed_request(data));
