import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple


KEYWORDS = {
    'class', 'constructor', 'function', 'method', 'field', 'static', 'var',
    'int', 'char', 'boolean', 'void', 'let', 'do', 'if', 'else', 'while',
    'return', 'true', 'false', 'null', 'this',
}

SYMBOLS = set('{}()[].,;+-*/&|<>=~')

SEGMENTS = {
    'static': 'static',
    'field': 'this',
    'arg': 'argument',
    'var': 'local',
}

BINARY_OPS = {
    '+': [('add',)],
    '-': [('sub',)],
    '&': [('and',)],
    '|': [('or',)],
    '<': [('lt',)],
    '>': [('gt',)],
    '=': [('eq',)],
    '*': [('call', 'Math.multiply', 2)],
    '/': [('call', 'Math.divide', 2)],
}


class Token(NamedTuple):
    kind: str
    value: str


@dataclass(frozen=True)
class Symbol:
    type_name: str
    kind: str
    index: int


class SymbolTable:
    def __init__(self):
        self.reset()

    def reset(self):
        self.entries = {}
        self.counts = {'static': 0, 'field': 0, 'arg': 0, 'var': 0}

    def define(self, name, type_name, kind):
        if name in self.entries:
            raise SyntaxError(f"duplicate symbol: {name}")
        self.entries[name] = Symbol(type_name, kind, self.counts[kind])
        self.counts[kind] += 1

    def lookup(self, name):
        return self.entries.get(name)

    def var_count(self, kind):
        return self.counts[kind]


def tokenize(source):
    tokens = []
    pos = 0
    size = len(source)
    while pos < size:
        ch = source[pos]
        if ch.isspace():
            pos += 1
            continue
        if source.startswith('//', pos):
            end = source.find('\n', pos)
            pos = size if end == -1 else end + 1
            continue
        if source.startswith('/*', pos):
            end = source.find('*/', pos + 2)
            if end == -1:
                raise SyntaxError('unterminated block comment')
            pos = end + 2
            continue
        if ch == '"':
            end = source.find('"', pos + 1)
            if end == -1:
                raise SyntaxError('unterminated string constant')
            value = source[pos + 1:end]
            if '\n' in value:
                raise SyntaxError('newline inside string constant')
            tokens.append(Token('stringConstant', value))
            pos = end + 1
            continue
        if ch in SYMBOLS:
            tokens.append(Token('symbol', ch))
            pos += 1
            continue
        if ch.isdigit():
            end = pos
            while end < size and source[end].isdigit():
                end += 1
            value = source[pos:end]
            if int(value) > 32767:
                raise SyntaxError(f"integer constant out of range: {value}")
            tokens.append(Token('integerConstant', value))
            pos = end
            continue
        if ch.isalpha() or ch == '_':
            end = pos
            while end < size and (source[end].isalnum() or source[end] == '_'):
                end += 1
            value = source[pos:end]
            kind = 'keyword' if value in KEYWORDS else 'identifier'
            tokens.append(Token(kind, value))
            pos = end
            continue
        raise SyntaxError(f"unexpected character: {ch!r}")
    return tokens


def scan_subroutine_kinds(tokens):
    kinds = {}
    for pos, token in enumerate(tokens):
        if token.kind == 'keyword' and token.value in ('constructor', 'function', 'method'):
            if pos + 2 < len(tokens) and tokens[pos + 2].kind == 'identifier':
                kinds[tokens[pos + 2].value] = token.value
    return kinds


class CompilationEngine:
    def __init__(self, tokens, subroutine_kinds):
        self.tokens = tokens
        self.subroutine_kinds = subroutine_kinds
        self.pos = 0
        self.lines = []
        self.class_name = ''
        self.class_symbols = SymbolTable()
        self.subroutine_symbols = SymbolTable()
        self.label_counter = 0

    def peek(self, offset=0):
        index = self.pos + offset
        return self.tokens[index] if index < len(self.tokens) else None

    def advance(self):
        token = self.peek()
        if token is None:
            raise SyntaxError('unexpected end of file')
        self.pos += 1
        return token

    def expect(self, kind, value=None):
        token = self.advance()
        if token.kind != kind or (value is not None and token.value != value):
            wanted = kind if value is None else f"{kind} {value!r}"
            raise SyntaxError(f"expected {wanted}, got {token.kind} {token.value!r}")
        return token

    def write(self, *parts):
        self.lines.append(' '.join(str(part) for part in parts))

    def new_label(self):
        label = f"L{self.label_counter}"
        self.label_counter += 1
        return label

    def compile(self):
        self.expect('keyword', 'class')
        self.class_name = self.expect('identifier').value
        self.expect('symbol', '{')
        while self._at_keyword('static', 'field'):
            self.compile_class_var_dec()
        while self._at_keyword('constructor', 'function', 'method'):
            self.compile_subroutine()
        self.expect('symbol', '}')
        if self.peek() is not None:
            token = self.peek()
            raise SyntaxError(f"unexpected trailing token: {token.value!r}")
        return self.lines

    def _at_keyword(self, *values):
        token = self.peek()
        return token is not None and token.kind == 'keyword' and token.value in values

    def _at_symbol(self, value):
        token = self.peek()
        return token is not None and token.kind == 'symbol' and token.value == value

    def define_names(self, table, type_name, kind):
        while True:
            name = self.expect('identifier').value
            table.define(name, type_name, kind)
            if self._at_symbol(','):
                self.advance()
                continue
            self.expect('symbol', ';')
            return

    def compile_class_var_dec(self):
        kind = self.advance().value
        type_name = self.advance().value
        self.define_names(self.class_symbols, type_name, kind)

    def compile_subroutine(self):
        kind = self.advance().value
        self.advance()
        name = self.expect('identifier').value
        self.expect('symbol', '(')
        self.subroutine_symbols.reset()
        if not self._at_symbol(')'):
            while True:
                type_name = self.advance().value
                param_name = self.expect('identifier').value
                self.subroutine_symbols.define(param_name, type_name, 'arg')
                if self._at_symbol(','):
                    self.advance()
                    continue
                break
        self.expect('symbol', ')')
        self.expect('symbol', '{')
        while self._at_keyword('var'):
            self.advance()
            type_name = self.advance().value
            self.define_names(self.subroutine_symbols, type_name, 'var')

        self.write('function', f"{self.class_name}.{name}", self.subroutine_symbols.var_count('var'))
        if kind == 'constructor':
            self.write('push constant', self.class_symbols.var_count('field'))
            self.write('call Memory.alloc 1')
            self.write('pop pointer 0')
        elif kind == 'method':
            self.write('push argument 0')
            self.write('pop pointer 0')

        self.compile_statements()
        self.expect('symbol', '}')

    def compile_statements(self):
        while self._at_keyword('let', 'if', 'while', 'do', 'return'):
            token = self.peek().value
            if token == 'let':
                self.compile_let()
            elif token == 'if':
                self.compile_if()
            elif token == 'while':
                self.compile_while()
            elif token == 'do':
                self.compile_do()
            else:
                self.compile_return()

    def resolve(self, name):
        symbol = self.subroutine_symbols.lookup(name)
        if symbol is None:
            symbol = self.class_symbols.lookup(name)
        if symbol is None:
            raise SyntaxError(f"undefined symbol: {name}")
        return symbol

    def push_symbol(self, name):
        symbol = self.resolve(name)
        self.write('push', SEGMENTS[symbol.kind], symbol.index)

    def pop_symbol(self, name):
        symbol = self.resolve(name)
        self.write('pop', SEGMENTS[symbol.kind], symbol.index)

    def compile_let(self):
        self.expect('keyword', 'let')
        name = self.expect('identifier').value
        is_indexed = self._at_symbol('[')
        if is_indexed:
            self.push_symbol(name)
            self.advance()
            self.compile_expression()
            self.expect('symbol', ']')
            self.write('add')
        self.expect('symbol', '=')
        self.compile_expression()
        self.expect('symbol', ';')
        if is_indexed:
            self.write('pop temp 0')
            self.write('pop pointer 1')
            self.write('push temp 0')
            self.write('pop that 0')
        else:
            self.pop_symbol(name)

    def compile_if(self):
        self.expect('keyword', 'if')
        self.expect('symbol', '(')
        self.compile_expression()
        self.expect('symbol', ')')
        then_label = self.new_label()
        else_label = self.new_label()
        end_label = self.new_label()
        self.write('if-goto', then_label)
        self.write('goto', else_label)
        self.write('label', then_label)
        self.expect('symbol', '{')
        self.compile_statements()
        self.expect('symbol', '}')
        self.write('goto', end_label)
        self.write('label', else_label)
        if self._at_keyword('else'):
            self.advance()
            self.expect('symbol', '{')
            self.compile_statements()
            self.expect('symbol', '}')
        self.write('label', end_label)

    def compile_while(self):
        self.expect('keyword', 'while')
        begin_label = self.new_label()
        body_label = self.new_label()
        end_label = self.new_label()
        self.write('label', begin_label)
        self.expect('symbol', '(')
        self.compile_expression()
        self.expect('symbol', ')')
        self.write('if-goto', body_label)
        self.write('goto', end_label)
        self.write('label', body_label)
        self.expect('symbol', '{')
        self.compile_statements()
        self.expect('symbol', '}')
        self.write('goto', begin_label)
        self.write('label', end_label)

    def compile_do(self):
        self.expect('keyword', 'do')
        self.compile_subroutine_call()
        self.expect('symbol', ';')
        self.write('pop temp 0')

    def compile_return(self):
        self.expect('keyword', 'return')
        if self._at_symbol(';'):
            self.write('push constant 0')
        else:
            self.compile_expression()
        self.expect('symbol', ';')
        self.write('return')

    def compile_expression(self):
        self.compile_term()
        while self.peek() is not None and self.peek().kind == 'symbol' and self.peek().value in BINARY_OPS:
            op = self.advance().value
            self.compile_term()
            for instruction in BINARY_OPS[op]:
                self.write(*instruction)

    def compile_term(self):
        token = self.peek()
        if token is None:
            raise SyntaxError('expected term, got end of file')
        if token.kind == 'integerConstant':
            self.advance()
            self.write('push constant', token.value)
            return
        if token.kind == 'stringConstant':
            self.advance()
            self.write('push constant', len(token.value))
            self.write('call String.new 1')
            for char in token.value:
                self.write('push constant', ord(char))
                self.write('call String.appendChar 2')
            return
        if token.kind == 'keyword':
            if token.value == 'true':
                self.advance()
                self.write('push constant 0')
                self.write('not')
            elif token.value in ('false', 'null'):
                self.advance()
                self.write('push constant 0')
            elif token.value == 'this':
                self.advance()
                self.write('push pointer 0')
            else:
                raise SyntaxError(f"unexpected keyword in expression: {token.value!r}")
            return
        if token.kind == 'symbol' and token.value == '(':
            self.advance()
            self.compile_expression()
            self.expect('symbol', ')')
            return
        if token.kind == 'symbol' and token.value in ('-', '~'):
            self.advance()
            self.compile_term()
            self.write('neg' if token.value == '-' else 'not')
            return
        if token.kind == 'identifier':
            following = self.peek(1)
            if following is not None and following.kind == 'symbol' and following.value in ('(', '.'):
                self.compile_subroutine_call()
                return
            name = self.advance().value
            if self._at_symbol('['):
                self.advance()
                self.compile_expression()
                self.expect('symbol', ']')
                self.push_symbol(name)
                self.write('add')
                self.write('pop pointer 1')
                self.write('push that 0')
            else:
                self.push_symbol(name)
            return
        raise SyntaxError(f"unexpected token in expression: {token.value!r}")

    def compile_subroutine_call(self):
        first = self.expect('identifier').value
        if self._at_symbol('('):
            self.advance()
            arg_count = self.compile_expression_list()
            self.expect('symbol', ')')
            if self.subroutine_kinds.get(first) == 'method':
                self.write('push pointer 0')
                arg_count += 1
            self.write('call', f"{self.class_name}.{first}", arg_count)
            return
        self.expect('symbol', '.')
        second = self.expect('identifier').value
        self.advance()
        arg_count = self.compile_expression_list()
        self.expect('symbol', ')')
        symbol = self.subroutine_symbols.lookup(first)
        if symbol is None:
            symbol = self.class_symbols.lookup(first)
        if symbol is not None:
            self.write('push', SEGMENTS[symbol.kind], symbol.index)
            arg_count += 1
            prefix = symbol.type_name
        else:
            prefix = first
        self.write('call', f"{prefix}.{second}", arg_count)

    def compile_expression_list(self):
        count = 0
        if not self._at_symbol(')'):
            self.compile_expression()
            count = 1
            while self._at_symbol(','):
                self.advance()
                self.compile_expression()
                count += 1
        return count


def compile_source(source):
    tokens = tokenize(source)
    kinds = scan_subroutine_kinds(tokens)
    engine = CompilationEngine(tokens, kinds)
    lines = engine.compile()
    return '\n'.join(lines) + '\n'


def compile_file(source_path, output_path=None):
    source_path = Path(source_path)
    source = source_path.read_text(encoding='utf-8-sig')
    vm_code = compile_source(source)
    if output_path is None:
        output_path = source_path.with_suffix('.vm')
    output_path = Path(output_path)
    output_path.write_text(vm_code, encoding='utf-8')
    return output_path


def compile_directory(directory):
    directory = Path(directory)
    outputs = []
    for source_path in sorted(directory.glob('*.jack')):
        outputs.append(compile_file(source_path))
    return outputs


def main(argv=None):
    parser = argparse.ArgumentParser(description='Jack compiler: .jack to .vm')
    parser.add_argument('target', help='a .jack file or a directory of .jack files')
    parser.add_argument('-o', '--output', help='output .vm path for single-file mode')
    args = parser.parse_args(argv)

    target = Path(args.target)
    if target.is_file():
        output = compile_file(target, args.output)
        print(f"compiled: {output}")
    elif target.is_dir():
        outputs = compile_directory(target)
        for output in outputs:
            print(f"compiled: {output}")
    else:
        parser.error(f"path not found: {target}")


if __name__ == '__main__':
    main()
