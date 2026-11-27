import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import jack2vm


def find_root():
    path = Path(__file__).resolve()
    for candidate in (path.parent, *path.parents):
        if (candidate / 'Homework' / '_co' / '11').is_dir():
            return candidate
    raise RuntimeError('cannot locate the repository root')


ROOT = find_root()
PROJECT_ROOT = ROOT / 'Homework' / '_co' / '11'

SEGMENT_BASES = {
    'local': 'lcl',
    'argument': 'arg',
    'this': 'this_ptr',
    'that': 'that_ptr',
}

LABEL_OPS = {'label', 'goto', 'if-goto'}


def wrap16(value):
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


class VmString:
    def __init__(self):
        self.chars = []

    def append(self, code):
        self.chars.append(chr(code) if 0 <= code <= 0x10FFFF else '?')

    def __str__(self):
        return ''.join(self.chars)


class VM:
    def __init__(self, directory):
        self.program = []
        self.labels = {}
        self.functions = {}
        self.load(directory)
        self.start()

    def load(self, directory):
        current_function = ''
        for vm_file in sorted(Path(directory).glob('*.vm')):
            for raw_line in vm_file.read_text(encoding='utf-8').splitlines():
                clean = raw_line.split('//', 1)[0].strip()
                if not clean:
                    continue
                parts = clean.split()
                if parts[0] == 'function':
                    current_function = parts[1]
                    self.functions[parts[1]] = len(self.program)
                elif parts[0] in LABEL_OPS:
                    parts[1] = f"{current_function}${parts[1]}"
                self.program.append(tuple(parts))
        for index, instruction in enumerate(self.program):
            if instruction[0] == 'label':
                self.labels[instruction[1]] = index

    def start(self, preset=None, inputs=None):
        self.ram = {}
        self.static = {}
        self.strings = {}
        self.string_next = 1
        self.heap_next = 2048
        self.output = []
        self.inputs = list(inputs or [])
        self.sp = 256
        self.lcl = 0
        self.arg = 0
        self.this_ptr = 0
        self.that_ptr = 0
        self.current_class = ''
        self.call_stack = []
        self.ip = -1
        self.return_value = None
        if preset:
            for address, value in preset.items():
                self.ram[address] = wrap16(value)

    def invoke(self, name, args=()):
        self.sp = 256
        self.call_stack = []
        self.return_value = None
        for value in args:
            self.push(value)
        self.enter(name, len(args), -1, '')
        while self.ip != -1:
            self.step()
        return self.return_value

    def run(self, name, args=(), preset=None, inputs=None):
        self.start(preset=preset, inputs=inputs)
        return self.invoke(name, args)

    def push(self, value):
        self.ram[self.sp] = wrap16(value)
        self.sp += 1

    def pop(self):
        self.sp -= 1
        return self.ram.get(self.sp, 0)

    def read_segment(self, segment, index):
        if segment == 'constant':
            return index
        if segment == 'static':
            return self.static.get((self.current_class, index), 0)
        if segment == 'temp':
            return self.ram.get(5 + index, 0)
        if segment == 'pointer':
            return self.this_ptr if index == 0 else self.that_ptr
        return self.ram.get(getattr(self, SEGMENT_BASES[segment]) + index, 0)

    def write_segment(self, segment, index, value):
        value = wrap16(value)
        if segment == 'static':
            self.static[(self.current_class, index)] = value
        elif segment == 'temp':
            self.ram[5 + index] = value
        elif segment == 'pointer':
            if index == 0:
                self.this_ptr = value
            else:
                self.that_ptr = value
        elif segment == 'constant':
            raise ValueError('cannot write to constant segment')
        else:
            self.ram[getattr(self, SEGMENT_BASES[segment]) + index] = value

    def enter(self, name, arg_count, return_ip, return_class):
        self.push(return_ip)
        for attribute in ('lcl', 'arg', 'this_ptr', 'that_ptr'):
            self.push(getattr(self, attribute))
        self.arg = self.sp - 5 - arg_count
        self.lcl = self.sp
        self.call_stack.append((return_ip, return_class))
        self.current_class = name.split('.')[0]
        self.ip = self.functions[name]

    def native_alloc(self, size):
        base = self.heap_next
        self.heap_next += max(size, 1)
        return base

    def native_read_int(self, prompt):
        self.native_print_string(prompt)
        if not self.inputs:
            raise RuntimeError('Keyboard.readInt called with empty input queue')
        return self.inputs.pop(0)

    def native_divide(self, left, right):
        if right == 0:
            return 0
        quotient = abs(left) // abs(right)
        return wrap16(-quotient if (left < 0) != (right < 0) else quotient)

    def native_string_new(self, length):
        handle = self.string_next
        self.string_next += 1
        self.strings[handle] = VmString()
        return handle

    def native_append_char(self, handle, code):
        self.strings[handle].append(code)
        return handle

    def native_print_string(self, handle):
        self.output.append(str(self.strings.get(handle, VmString())))

    def natives(self):
        return {
            'Memory.alloc': self.native_alloc,
            'Array.new': self.native_alloc,
            'Memory.deAlloc': lambda address: None,
            'Memory.peek': lambda address: self.ram.get(address, 0),
            'Memory.poke': lambda address, value: self.write_ram(address, value),
            'Math.abs': lambda value: wrap16(abs(value)),
            'Math.multiply': lambda left, right: wrap16(left * right),
            'Math.divide': self.native_divide,
            'String.new': self.native_string_new,
            'String.appendChar': self.native_append_char,
            'Output.printString': self.native_print_string,
            'Output.printInt': lambda value: self.output.append(str(value)),
            'Output.println': lambda: self.output.append('\n'),
            'Output.moveCursor': lambda row, column: None,
            'Keyboard.keyPressed': lambda: 0,
            'Keyboard.readInt': self.native_read_int,
            'Screen.clearScreen': lambda: None,
            'Screen.setColor': lambda color: None,
            'Screen.drawRectangle': lambda x1, y1, x2, y2: None,
            'Sys.wait': lambda duration: None,
        }

    def write_ram(self, address, value):
        self.ram[address] = wrap16(value)

    def step(self):
        instruction = self.program[self.ip]
        op = instruction[0]
        next_ip = self.ip + 1

        if op == 'push':
            self.push(self.read_segment(instruction[1], int(instruction[2])))
        elif op == 'pop':
            self.write_segment(instruction[1], int(instruction[2]), self.pop())
        elif op in ('add', 'sub', 'and', 'or', 'lt', 'gt', 'eq'):
            right = self.pop()
            left = self.pop()
            if op == 'add':
                result = wrap16(left + right)
            elif op == 'sub':
                result = wrap16(left - right)
            elif op == 'and':
                result = wrap16(left & right)
            elif op == 'or':
                result = wrap16(left | right)
            elif op == 'lt':
                result = -1 if left < right else 0
            elif op == 'gt':
                result = -1 if left > right else 0
            else:
                result = -1 if left == right else 0
            self.push(result)
        elif op in ('neg', 'not'):
            value = self.pop()
            self.push(wrap16(-value if op == 'neg' else ~value))
        elif op == 'label':
            pass
        elif op == 'goto':
            next_ip = self.labels[instruction[1]]
        elif op == 'if-goto':
            if self.pop() != 0:
                next_ip = self.labels[instruction[1]]
        elif op == 'function':
            for _ in range(int(instruction[2])):
                self.push(0)
        elif op == 'call':
            name = instruction[1]
            arg_count = int(instruction[2])
            if name in self.natives():
                args = [self.pop() for _ in range(arg_count)][::-1]
                result = self.natives()[name](*args)
                self.push(0 if result is None else result)
            else:
                self.enter(name, arg_count, self.ip + 1, self.current_class)
                next_ip = self.functions[name]
        elif op == 'return':
            self.return_value = self.pop()
            frame = self.lcl
            return_ip = self.ram.get(frame - 5, -1)
            self.ram[self.arg] = self.return_value
            self.sp = self.arg + 1
            self.that_ptr = self.ram.get(frame - 1, 0)
            self.this_ptr = self.ram.get(frame - 2, 0)
            self.arg = self.ram.get(frame - 3, 0)
            self.lcl = self.ram.get(frame - 4, 0)
            _, self.current_class = self.call_stack.pop()
            next_ip = return_ip
        else:
            raise ValueError(f"unknown VM command: {op}")
        self.ip = next_ip


def validate_vm(vm_code, name):
    simple_ops = {'add', 'sub', 'neg', 'eq', 'gt', 'lt', 'and', 'or', 'not', 'return'}
    segments = {'constant', 'local', 'argument', 'this', 'that', 'temp', 'pointer', 'static'}
    for line_number, raw_line in enumerate(vm_code.splitlines(), start=1):
        clean = raw_line.split('//', 1)[0].strip()
        if not clean:
            continue
        parts = clean.split()
        op = parts[0]
        if op in simple_ops:
            if len(parts) != 1:
                raise AssertionError(f"{name}:{line_number}: bad {op}")
        elif op in ('push', 'pop'):
            if len(parts) != 3 or parts[1] not in segments or not parts[2].isdigit():
                raise AssertionError(f"{name}:{line_number}: bad {op}")
        elif op in LABEL_OPS:
            if len(parts) != 2:
                raise AssertionError(f"{name}:{line_number}: bad {op}")
        elif op in ('function', 'call'):
            if len(parts) != 3 or not parts[2].isdigit():
                raise AssertionError(f"{name}:{line_number}: bad {op}")
        else:
            raise AssertionError(f"{name}:{line_number}: unknown command {op}")


def compile_projects():
    outputs = []
    for project in sorted(PROJECT_ROOT.iterdir()):
        if project.is_dir():
            outputs.extend(jack2vm.compile_directory(project))
    assert len(outputs) == 11, f"expected 11 .vm files, got {len(outputs)}"
    for output in outputs:
        validate_vm(output.read_text(encoding='utf-8'), str(output))
    print(f"PASS compiled {len(outputs)} .vm files from 6 Chapter 11 projects")


def test_seven():
    vm = VM(PROJECT_ROOT / 'Seven')
    vm.run('Main.main')
    assert ''.join(vm.output) == '7', vm.output
    print('PASS Seven: Output.printInt(1 + (2 * 3)) -> 7')


def test_average():
    vm = VM(PROJECT_ROOT / 'Average')
    vm.run('Main.main', inputs=[3, 10, 20, 30])
    expected = 'How many numbers? Enter a number: Enter a number: Enter a number: The average is 20'
    assert ''.join(vm.output) == expected, vm.output
    print('PASS Average: average of 10, 20, 30 -> 20')


def test_complex_arrays():
    vm = VM(PROJECT_ROOT / 'ComplexArrays')
    vm.run('Main.main')
    expected = (
        'Test 1: expected result: 5; actual result: 5\n'
        'Test 2: expected result: 40; actual result: 40\n'
        'Test 3: expected result: 0; actual result: 0\n'
        'Test 4: expected result: 77; actual result: 77\n'
        'Test 5: expected result: 110; actual result: 110\n'
    )
    assert ''.join(vm.output) == expected, vm.output
    print('PASS ComplexArrays: all five array tests match expected results')


def test_convert_to_bin():
    value = 0x1234
    vm = VM(PROJECT_ROOT / 'ConvertToBin')
    vm.run('Main.main', preset={8000: value})
    bits = [(value >> offset) & 1 for offset in range(16)]
    actual = [vm.ram.get(8001 + offset) for offset in range(16)]
    assert actual == bits, actual
    print(f"PASS ConvertToBin: RAM[8000]={value} -> {''.join(str(bit) for bit in bits)}")


def test_square():
    vm = VM(PROJECT_ROOT / 'Square')
    vm.start()
    square = vm.invoke('Square.new', [0, 0, 30])
    assert [vm.ram.get(square + offset) for offset in range(3)] == [0, 0, 30]
    vm.invoke('Square.incSize', [square])
    assert vm.ram.get(square + 2) == 32
    vm.invoke('Square.moveDown', [square])
    assert vm.ram.get(square + 1) == 2
    vm.invoke('Square.dispose', [square])
    print('PASS Square: constructor, incSize, moveDown and dispose run correctly')


def test_pong():
    vm = VM(PROJECT_ROOT / 'Pong')
    vm.start()
    vm.invoke('PongGame.newInstance')
    game = vm.static[('PongGame', 0)]
    instance = vm.invoke('PongGame.getInstance')
    assert game == instance
    assert vm.ram.get(game + 6) == 50
    assert vm.ram.get(game + 2) == 0
    assert vm.ram.get(game + 4) == 0
    print('PASS Pong: PongGame.newInstance/getInstance and constructor run correctly')


def main():
    compile_projects()
    test_seven()
    test_average()
    test_complex_arrays()
    test_convert_to_bin()
    test_square()
    test_pong()
    print('All Chapter 11 tests passed.')


if __name__ == '__main__':
    main()
