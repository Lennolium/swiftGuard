#!/usr/bin/perl
# Validate the interpreter tree before it can be launched with privilege.
use strict;
use warnings;
use Cwd qw(realpath);
use File::Find;
use File::Basename qw(dirname);

@ARGV == 1 or die "Expected one developer directory\n";
my $developer = $ARGV[0];
$developer =~ m{\A/[A-Za-z0-9_ .+/-]+\z} && $developer !~ m{//|/(?:\.|\.\.)(?:/|$)|/$}
    or die "Unsafe developer directory\n";

sub inspect {
    my ($path) = @_;
    $path !~ /[\n\r]/ or die "Unsafe interpreter filename\n";
    my @s = lstat($path);
    @s or die "Cannot inspect $path\n";
    $s[4] == 0 or die "Non-root-owned interpreter entry: $path\n";
    my $kind = $s[2] & 0170000;
    if ($kind != 0120000) {
        ($s[2] & 0022) == 0 or die "Writable interpreter entry: $path\n";
        ($kind == 0040000 || ($kind == 0100000 && $s[3] == 1))
            or die "Unsafe interpreter entry: $path\n";
    }
    open(my $ls, '-|', '/bin/ls', '-lde', $path)
        or die "Cannot inspect interpreter ACL: $path\n";
    my @lines = <$ls>;
    close($ls) or die "Cannot inspect interpreter ACL: $path\n";
    @lines == 1 && $lines[0] =~ /^[bcdlps-][rwxstST-]{9}(?:\@)?\s/
        or die "Interpreter ACL or unverifiable metadata: $path\n";
    return $kind;
}

sub ancestors {
    my ($path) = @_;
    my @parts = split '/', $path;
    my $current = '';
    inspect('/');
    for my $part (@parts) {
        next if $part eq '';
        $current .= '/' . $part;
        inspect($current) == 0040000 or die "Symlink or non-directory: $current\n";
    }
}

ancestors($developer);
my $framework = "$developer/Library/Frameworks/Python3.framework";
ancestors($framework);
my $python = "$developer/usr/bin/python3";
ancestors(dirname($python));
inspect($python);
my $resolved = realpath($python) or die "Cannot resolve interpreter\n";
index($resolved, "$framework/") == 0 or die "Interpreter escapes Python framework\n";
find({no_chdir => 1, wanted => sub {
    my $path = $File::Find::name;
    my $kind = inspect($path);
    if ($kind == 0120000) {
        my $link = readlink($path);
        defined($link) && $link !~ m{\A/} && $link !~ /[\n\r]/
            or die "Unsafe framework link: $path\n";
        my @parts = split '/', dirname($path);
        for my $part (split '/', $link) {
            next if $part eq '' || $part eq '.';
            if ($part eq '..') { pop @parts; }
            else { push @parts, $part; }
            my $next = join('/', @parts);
            ($next eq $framework || index($next, "$framework/") == 0)
                or die "Framework link escapes: $path\n";
        }
        my $target = realpath($path) or die "Cannot resolve framework link: $path\n";
        ($target eq $framework || index($target, "$framework/") == 0)
            or die "Framework link escapes: $path\n";
    }
}}, $framework);
-x $resolved or die "Interpreter is not executable\n";
print "$resolved\n";
