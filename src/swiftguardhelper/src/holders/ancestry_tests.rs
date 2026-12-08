use super::*;

/// Both chains may share ancestors, including at the exact lookup limit.
#[test]
fn complete_ancestries_at_the_depth_limit_are_protected() {
    let start = MAX_ANCESTRY_DEPTH as i32 + 1;
    let result = protected_with([start, start - 1], |pid| Ok(pid - 1)).unwrap();
    assert_eq!(result, (0..=start).collect());
}

/// An incomplete worker or client chain must never return a partial set.
#[test]
fn incomplete_ancestry_disables_holder_termination() {
    let too_deep = MAX_ANCESTRY_DEPTH as i32 + 2;
    for starts in [[too_deep, 2], [2, too_deep]] {
        assert!(matches!(
            protected_with(starts, |pid| Ok(pid - 1)),
            Err(Error::Denied)
        ));
    }
    assert!(
        protected_with([2, 4], |pid| Ok(match pid {
            2 => 1,
            4 => 5,
            _ => 4,
        }))
        .is_err()
    );
    assert!(
        protected_with([2, 4], |pid| if pid == 4 {
            Err(Error::Denied)
        } else {
            Ok(1)
        })
        .is_err()
    );
}
