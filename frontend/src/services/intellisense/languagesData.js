/**
 * Offline Polyglot IntelliSense Data:
 * Java, JavaScript/TypeScript (supplemental snippets only), SQL, Go, Rust, PHP, Ruby, R, Shell/Bash
 */

// =============================================================================
// JAVA
// =============================================================================
export const JAVA_IMPORTS = [
  'util.*', 'util.Scanner', 'util.ArrayList', 'util.LinkedList', 'util.List',
  'util.HashMap', 'util.TreeMap', 'util.Map', 'util.HashSet', 'util.TreeSet', 'util.Set',
  'util.Queue', 'util.PriorityQueue', 'util.ArrayDeque', 'util.Stack', 'util.Arrays',
  'util.Collections', 'util.Comparator', 'util.stream.*', 'util.regex.*',
  'io.*', 'io.BufferedReader', 'io.InputStreamReader', 'io.IOException',
  'math.BigInteger', 'math.BigDecimal'
];

export const JAVA_CLASS_MEMBERS = {
  Scanner: [
    { label: 'nextInt', kind: 'Method', signature: 'int nextInt()', doc: 'Scans the next token of the input as an int.' },
    { label: 'nextLong', kind: 'Method', signature: 'long nextLong()', doc: 'Scans the next token of the input as a long.' },
    { label: 'nextDouble', kind: 'Method', signature: 'double nextDouble()', doc: 'Scans the next token of the input as a double.' },
    { label: 'nextLine', kind: 'Method', signature: 'String nextLine()', doc: 'Advances this scanner past the current line.' },
    { label: 'next', kind: 'Method', signature: 'String next()', doc: 'Finds and returns the next complete token.' },
    { label: 'hasNext', kind: 'Method', signature: 'boolean hasNext()', doc: 'Returns true if this scanner has another token.' },
    { label: 'hasNextInt', kind: 'Method', signature: 'boolean hasNextInt()', doc: 'Returns true if next token is an integer.' },
    { label: 'hasNextLine', kind: 'Method', signature: 'boolean hasNextLine()', doc: 'Returns true if there is another line in input.' },
    { label: 'close', kind: 'Method', signature: 'void close()', doc: 'Closes this scanner.' }
  ],
  BufferedReader: [
    { label: 'readLine', kind: 'Method', signature: 'String readLine() throws IOException', doc: 'Reads a line of text.' },
    { label: 'read', kind: 'Method', doc: 'Reads a single character.' },
    { label: 'ready', kind: 'Method', doc: 'Tells whether this stream is ready to be read.' },
    { label: 'close', kind: 'Method', doc: 'Closes the stream.' }
  ],
  StringTokenizer: [
    { label: 'nextToken', kind: 'Method', doc: 'Returns the next token from this string tokenizer.' },
    { label: 'hasMoreTokens', kind: 'Method', doc: 'Tests if there are more tokens available.' },
    { label: 'countTokens', kind: 'Method', doc: 'Calculates the number of times nextToken can be called.' }
  ],
  System: [
    { label: 'out.println', kind: 'Method', doc: 'Print line to stdout.' },
    { label: 'out.print', kind: 'Method', doc: 'Print to stdout without newline.' },
    { label: 'out.printf', kind: 'Method', doc: 'Formatted stdout print.' },
    { label: 'in', kind: 'Field', doc: 'Standard input stream.' },
    { label: 'err', kind: 'Field', doc: 'Standard error output stream.' },
    { label: 'currentTimeMillis', kind: 'Method', doc: 'Current time in milliseconds.' },
    { label: 'nanoTime', kind: 'Method', doc: 'High-resolution time source in nanoseconds.' },
    { label: 'arraycopy', kind: 'Method', doc: 'Copies an array from src to dest.' },
    { label: 'exit', kind: 'Method', doc: 'Terminates the currently running JVM.' }
  ],
  'System.out': [
    { label: 'println', kind: 'Method', signature: 'void println(Object x)', doc: 'Print line to stdout.' },
    { label: 'print', kind: 'Method', signature: 'void print(Object x)', doc: 'Print to stdout without newline.' },
    { label: 'printf', kind: 'Method', signature: 'PrintStream printf(String format, Object... args)', doc: 'Formatted stdout print.' }
  ],
  Math: [
    { label: 'sqrt', kind: 'Method', signature: 'double sqrt(double a)', doc: 'Correctly rounded positive square root.' },
    { label: 'pow', kind: 'Method', signature: 'double pow(double a, double b)', doc: 'Value of first argument raised to second argument.' },
    { label: 'abs', kind: 'Method', signature: 'int/long/double abs(x)', doc: 'Absolute value.' },
    { label: 'max', kind: 'Method', signature: 'max(a, b)', doc: 'Greater of two values.' },
    { label: 'min', kind: 'Method', signature: 'min(a, b)', doc: 'Smaller of two values.' },
    { label: 'floor', kind: 'Method', doc: 'Largest double <= argument that is an integer.' },
    { label: 'ceil', kind: 'Method', doc: 'Smallest double >= argument that is an integer.' },
    { label: 'round', kind: 'Method', doc: 'Closest long/int to argument.' },
    { label: 'log', kind: 'Method', doc: 'Natural logarithm (base e).' },
    { label: 'log10', kind: 'Method', doc: 'Base 10 logarithm.' },
    { label: 'random', kind: 'Method', doc: 'Double value >= 0.0 and < 1.0.' },
    { label: 'PI', kind: 'Constant', doc: 'Mathematical constant pi.' }
  ],
  Arrays: [
    { label: 'sort', kind: 'Method', signature: 'void sort(T[] a)', doc: 'Sorts the specified array into ascending order.' },
    { label: 'binarySearch', kind: 'Method', signature: 'int binarySearch(T[] a, T key)', doc: 'Searches sorted array for specified value using binary search.' },
    { label: 'fill', kind: 'Method', doc: 'Assigns specified value to each element of array.' },
    { label: 'copyOf', kind: 'Method', doc: 'Copies specified array, truncating or padding.' },
    { label: 'copyOfRange', kind: 'Method', doc: 'Copies specified range of array into new array.' },
    { label: 'asList', kind: 'Method', doc: 'Returns a fixed-size list backed by specified array.' },
    { label: 'toString', kind: 'Method', doc: 'Returns string representation of array contents.' },
    { label: 'deepToString', kind: 'Method', doc: 'Returns string representation of deep contents of nested array.' },
    { label: 'equals', kind: 'Method', doc: 'Returns true if two arrays are equal.' },
    { label: 'stream', kind: 'Method', doc: 'Returns a sequential Stream with the specified array as source.' }
  ],
  Collections: [
    { label: 'sort', kind: 'Method', signature: 'void sort(List<T> list[, Comparator<? super T> c])', doc: 'Sorts the specified list into ascending order.' },
    { label: 'reverse', kind: 'Method', doc: 'Reverses the order of elements in the specified list.' },
    { label: 'binarySearch', kind: 'Method', doc: 'Binary search on sorted list.' },
    { label: 'min', kind: 'Method', doc: 'Returns the minimum element of the given collection.' },
    { label: 'max', kind: 'Method', doc: 'Returns the maximum element of the given collection.' },
    { label: 'frequency', kind: 'Method', doc: 'Returns number of elements in collection equal to o.' },
    { label: 'swap', kind: 'Method', doc: 'Swaps the elements at the specified positions.' },
    { label: 'shuffle', kind: 'Method', doc: 'Randomly permutes the specified list.' },
    { label: 'reverseOrder', kind: 'Method', doc: 'Returns a Comparator imposing the reverse of natural ordering.' }
  ],
  String: [
    { label: 'length', kind: 'Method', doc: 'Returns the length of this string.' },
    { label: 'charAt', kind: 'Method', signature: 'char charAt(int index)', doc: 'Returns the char value at the specified index.' },
    { label: 'substring', kind: 'Method', signature: 'String substring(int beginIndex[, int endIndex])', doc: 'Returns a substring of this string.' },
    { label: 'indexOf', kind: 'Method', doc: 'Returns the index of first occurrence.' },
    { label: 'lastIndexOf', kind: 'Method', doc: 'Returns the index of last occurrence.' },
    { label: 'equals', kind: 'Method', doc: 'Compares this string to the specified object.' },
    { label: 'equalsIgnoreCase', kind: 'Method', doc: 'Compares ignoring case.' },
    { label: 'compareTo', kind: 'Method', doc: 'Compares two strings lexicographically.' },
    { label: 'contains', kind: 'Method', doc: 'Returns true if this string contains sequence s.' },
    { label: 'startsWith', kind: 'Method', doc: 'Tests if this string starts with the specified prefix.' },
    { label: 'endsWith', kind: 'Method', doc: 'Tests if this string ends with the specified suffix.' },
    { label: 'split', kind: 'Method', doc: 'Splits this string around matches of the regex.' },
    { label: 'trim', kind: 'Method', doc: 'Returns a string with leading and trailing whitespace removed.' },
    { label: 'toLowerCase', kind: 'Method', doc: 'Converts all characters to lower case.' },
    { label: 'toUpperCase', kind: 'Method', doc: 'Converts all characters to upper case.' },
    { label: 'toCharArray', kind: 'Method', doc: 'Converts this string to a new character array.' },
    { label: 'replace', kind: 'Method', doc: 'Replaces each substring matching target.' },
    { label: 'isEmpty', kind: 'Method', doc: 'Returns true if length() is 0.' },
    { label: 'valueOf', kind: 'Method', doc: 'Static: returns string representation of argument.' },
    { label: 'join', kind: 'Method', doc: 'Static: joins elements with delimiter.' }
  ],
  StringBuilder: [
    { label: 'append', kind: 'Method', doc: 'Appends string representation of argument.' },
    { label: 'insert', kind: 'Method', doc: 'Inserts string at offset.' },
    { label: 'deleteCharAt', kind: 'Method', doc: 'Removes char at specified position.' },
    { label: 'reverse', kind: 'Method', doc: 'Reverses the character sequence in place.' },
    { label: 'toString', kind: 'Method', doc: 'Returns a String representing the data.' },
    { label: 'length', kind: 'Method', doc: 'Returns the length (character count).' },
    { label: 'charAt', kind: 'Method', doc: 'Returns char at index.' },
    { label: 'setCharAt', kind: 'Method', doc: 'Sets char at index.' }
  ],
  List: [
    { label: 'add', kind: 'Method', doc: 'Appends element to list.' },
    { label: 'get', kind: 'Method', doc: 'Returns element at specified position.' },
    { label: 'set', kind: 'Method', doc: 'Replaces element at specified position.' },
    { label: 'remove', kind: 'Method', doc: 'Removes element at index or first occurrence of object.' },
    { label: 'size', kind: 'Method', doc: 'Returns number of elements in list.' },
    { label: 'isEmpty', kind: 'Method', doc: 'Returns true if list contains no elements.' },
    { label: 'contains', kind: 'Method', doc: 'Returns true if list contains element.' },
    { label: 'clear', kind: 'Method', doc: 'Removes all elements from list.' },
    { label: 'indexOf', kind: 'Method', doc: 'Returns index of first occurrence.' },
    { label: 'subList', kind: 'Method', doc: 'Returns a view of the portion of this list.' },
    { label: 'toArray', kind: 'Method', doc: 'Returns an array containing all elements.' },
    { label: 'sort', kind: 'Method', doc: 'Sorts this list according to comparator.' }
  ],
  Map: [
    { label: 'put', kind: 'Method', doc: 'Associates value with key in map.' },
    { label: 'get', kind: 'Method', doc: 'Returns value for key, or null.' },
    { label: 'getOrDefault', kind: 'Method', doc: 'Returns value for key, or defaultValue.' },
    { label: 'putIfAbsent', kind: 'Method', doc: 'Puts value if key is not already mapped.' },
    { label: 'containsKey', kind: 'Method', doc: 'Returns true if map contains key.' },
    { label: 'containsValue', kind: 'Method', doc: 'Returns true if map maps one or more keys to value.' },
    { label: 'remove', kind: 'Method', doc: 'Removes mapping for key.' },
    { label: 'size', kind: 'Method', doc: 'Returns number of key-value mappings.' },
    { label: 'isEmpty', kind: 'Method', doc: 'Returns true if map has no mappings.' },
    { label: 'keySet', kind: 'Method', doc: 'Returns a Set view of keys.' },
    { label: 'values', kind: 'Method', doc: 'Returns a Collection view of values.' },
    { label: 'entrySet', kind: 'Method', doc: 'Returns a Set view of Map.Entry mappings.' },
    { label: 'computeIfAbsent', kind: 'Method', doc: 'Computes value if key is absent.' },
    { label: 'merge', kind: 'Method', doc: 'Merges value with remapping function.' }
  ],
  Set: [
    { label: 'add', kind: 'Method', doc: 'Adds element to set if not already present.' },
    { label: 'remove', kind: 'Method', doc: 'Removes element from set if present.' },
    { label: 'contains', kind: 'Method', doc: 'Returns true if set contains element.' },
    { label: 'size', kind: 'Method', doc: 'Returns number of elements in set.' },
    { label: 'isEmpty', kind: 'Method', doc: 'Returns true if set contains no elements.' },
    { label: 'clear', kind: 'Method', doc: 'Removes all elements from set.' }
  ],
  Queue: [
    { label: 'offer', kind: 'Method', doc: 'Inserts element into queue.' },
    { label: 'add', kind: 'Method', doc: 'Inserts element into queue.' },
    { label: 'poll', kind: 'Method', doc: 'Retrieves and removes head of queue, or null if empty.' },
    { label: 'peek', kind: 'Method', doc: 'Retrieves without removing head of queue, or null if empty.' },
    { label: 'size', kind: 'Method', doc: 'Returns number of elements.' },
    { label: 'isEmpty', kind: 'Method', doc: 'Returns true if empty.' }
  ],
  Stack: [
    { label: 'push', kind: 'Method', doc: 'Pushes an item onto the top of stack.' },
    { label: 'pop', kind: 'Method', doc: 'Removes and returns object at top of stack.' },
    { label: 'peek', kind: 'Method', doc: 'Looks at object at top of stack without removing it.' },
    { label: 'isEmpty', kind: 'Method', doc: 'Tests if this stack is empty.' },
    { label: 'size', kind: 'Method', doc: 'Returns number of elements.' }
  ],
  array: [
    { label: 'length', kind: 'Property', doc: 'Length of the array.' },
    { label: 'clone', kind: 'Method', doc: 'Creates and returns a shallow copy of the array.' }
  ],
  Integer: [
    { label: 'parseInt', kind: 'Method', doc: 'Parses string argument as signed decimal int.' },
    { label: 'valueOf', kind: 'Method', doc: 'Returns Integer object holding value.' },
    { label: 'toString', kind: 'Method', doc: 'Returns String representing integer.' },
    { label: 'MAX_VALUE', kind: 'Constant', doc: 'Maximum int value (2^31 - 1).' },
    { label: 'MIN_VALUE', kind: 'Constant', doc: 'Minimum int value (-2^31).' }
  ],
  Long: [
    { label: 'parseLong', kind: 'Method', doc: 'Parses string argument as signed decimal long.' },
    { label: 'MAX_VALUE', kind: 'Constant', doc: 'Maximum long value (2^63 - 1).' },
    { label: 'MIN_VALUE', kind: 'Constant', doc: 'Minimum long value (-2^63).' }
  ],
  Character: [
    { label: 'isDigit', kind: 'Method', doc: 'Determines if specified char is a digit.' },
    { label: 'isLetter', kind: 'Method', doc: 'Determines if specified char is a letter.' },
    { label: 'isLetterOrDigit', kind: 'Method', doc: 'Determines if char is letter or digit.' },
    { label: 'isWhitespace', kind: 'Method', doc: 'Determines if char is white space.' },
    { label: 'toLowerCase', kind: 'Method', doc: 'Converts char argument to lowercase.' },
    { label: 'toUpperCase', kind: 'Method', doc: 'Converts char argument to uppercase.' }
  ]
};

JAVA_CLASS_MEMBERS.ArrayList = JAVA_CLASS_MEMBERS.List;
JAVA_CLASS_MEMBERS.LinkedList = JAVA_CLASS_MEMBERS.List;
JAVA_CLASS_MEMBERS.HashMap = JAVA_CLASS_MEMBERS.Map;
JAVA_CLASS_MEMBERS.TreeMap = JAVA_CLASS_MEMBERS.Map;
JAVA_CLASS_MEMBERS.HashSet = JAVA_CLASS_MEMBERS.Set;
JAVA_CLASS_MEMBERS.TreeSet = JAVA_CLASS_MEMBERS.Set;
JAVA_CLASS_MEMBERS.PriorityQueue = JAVA_CLASS_MEMBERS.Queue;
JAVA_CLASS_MEMBERS.ArrayDeque = JAVA_CLASS_MEMBERS.Queue;

export const JAVA_BUILTINS = [
  { label: 'System.out.println', kind: 'Method', doc: 'Print line to stdout' },
  { label: 'System.out.print', kind: 'Method', doc: 'Print to stdout without newline' },
  { label: 'Scanner', kind: 'Class', doc: 'Scanner for stdin parsing' },
  { label: 'BufferedReader', kind: 'Class', doc: 'Fast line-based stdin reader' },
  { label: 'ArrayList', kind: 'Class', doc: 'Resizable-array List implementation' },
  { label: 'HashMap', kind: 'Class', doc: 'Hash table based Map' },
  { label: 'HashSet', kind: 'Class', doc: 'Hash table based Set' },
  { label: 'PriorityQueue', kind: 'Class', doc: 'Min-heap PriorityQueue' },
  { label: 'ArrayDeque', kind: 'Class', doc: 'Resizable-array Deque / Queue / Stack' },
  { label: 'StringBuilder', kind: 'Class', doc: 'Mutable sequence of characters' },
  { label: 'Arrays.sort', kind: 'Method', doc: 'Sorts specified array into ascending order' },
  { label: 'Collections.sort', kind: 'Method', doc: 'Sorts specified list into ascending order' },
  { label: 'Integer.parseInt', kind: 'Method', doc: 'Parse string as int' }
];

export const JAVA_KEYWORDS = [
  'abstract', 'assert', 'boolean', 'break', 'byte', 'case', 'catch', 'char',
  'class', 'const', 'continue', 'default', 'do', 'double', 'else', 'enum',
  'extends', 'final', 'finally', 'float', 'for', 'if', 'implements', 'import',
  'instanceof', 'int', 'interface', 'long', 'new', 'package', 'private',
  'protected', 'public', 'return', 'short', 'static', 'super', 'switch',
  'synchronized', 'this', 'throw', 'throws', 'try', 'void', 'volatile', 'while',
  'true', 'false', 'null', 'String'
];

export const JAVA_SNIPPETS = [];

// =============================================================================
// JAVASCRIPT / TYPESCRIPT / REACT (Supplemental brackets & hooks; TsWorker also runs)
// =============================================================================
export const JS_TS_MEMBERS = {
  console: [
    { label: 'log', kind: 'Method', signature: 'console.log(...data: any[])', doc: 'Outputs a message to the console.' },
    { label: 'error', kind: 'Method', signature: 'console.error(...data: any[])', doc: 'Outputs an error message to the console.' },
    { label: 'warn', kind: 'Method', signature: 'console.warn(...data: any[])', doc: 'Outputs a warning message to the console.' },
    { label: 'table', kind: 'Method', signature: 'console.table(tabularData)', doc: 'Displays tabular data as a table.' }
  ],
  Math: [
    { label: 'max', kind: 'Method', signature: 'Math.max(...values: number[])', doc: 'Returns the largest of zero or more numbers.' },
    { label: 'min', kind: 'Method', signature: 'Math.min(...values: number[])', doc: 'Returns the smallest of zero or more numbers.' },
    { label: 'abs', kind: 'Method', signature: 'Math.abs(x: number)', doc: 'Returns the absolute value of a number.' },
    { label: 'floor', kind: 'Method', signature: 'Math.floor(x: number)', doc: 'Returns the greatest integer less than or equal to x.' },
    { label: 'ceil', kind: 'Method', signature: 'Math.ceil(x: number)', doc: 'Returns the smallest integer greater than or equal to x.' },
    { label: 'round', kind: 'Method', signature: 'Math.round(x: number)', doc: 'Returns value rounded to nearest integer.' },
    { label: 'sqrt', kind: 'Method', signature: 'Math.sqrt(x: number)', doc: 'Returns the square root of a number.' },
    { label: 'pow', kind: 'Method', signature: 'Math.pow(x: number, y: number)', doc: 'Returns base x to the exponent y.' },
    { label: 'random', kind: 'Method', signature: 'Math.random()', doc: 'Returns a pseudorandom number between 0 and 1.' },
    { label: 'PI', kind: 'Constant', doc: 'Ratio of a circle circumference to its diameter (~3.14159).' }
  ],
  JSON: [
    { label: 'parse', kind: 'Method', signature: 'JSON.parse(text: string)', doc: 'Converts a JSON string into an object.' },
    { label: 'stringify', kind: 'Method', signature: 'JSON.stringify(value)', doc: 'Converts a JavaScript value to a JSON string.' }
  ],
  Object: [
    { label: 'keys', kind: 'Method', signature: 'Object.keys(o: object)', doc: 'Returns the names of enumerable own properties.' },
    { label: 'values', kind: 'Method', signature: 'Object.values(o: object)', doc: 'Returns an array of values of enumerable own properties.' },
    { label: 'entries', kind: 'Method', signature: 'Object.entries(o: object)', doc: 'Returns an array of [key, value] pairs.' },
    { label: 'assign', kind: 'Method', doc: 'Copies enumerable own properties from source objects to target.' }
  ],
  Array: [
    { label: 'isArray', kind: 'Method', signature: 'Array.isArray(arg: any)', doc: 'Returns true if arg is an Array.' },
    { label: 'from', kind: 'Method', signature: 'Array.from(iterable)', doc: 'Creates a new Array instance from an iterable.' }
  ],
  Promise: [
    { label: 'all', kind: 'Method', signature: 'Promise.all(values)', doc: 'Waits for all promises to be resolved.' },
    { label: 'resolve', kind: 'Method', doc: 'Returns a Promise resolved with given value.' },
    { label: 'reject', kind: 'Method', doc: 'Returns a Promise rejected with given reason.' }
  ],
  document: [
    { label: 'getElementById', kind: 'Method', signature: 'getElementById(elementId: string)', doc: 'Returns the Element whose id property matches the specified string.' },
    { label: 'querySelector', kind: 'Method', signature: 'querySelector(selectors: string)', doc: 'Returns the first Element matching the specified CSS selector(s).' },
    { label: 'querySelectorAll', kind: 'Method', signature: 'querySelectorAll(selectors: string)', doc: 'Returns a static NodeList of all matching Elements.' },
    { label: 'getElementsByClassName', kind: 'Method', signature: 'getElementsByClassName(classNames: string)', doc: 'Returns an HTMLCollection of elements with the given class name(s).' },
    { label: 'getElementsByTagName', kind: 'Method', signature: 'getElementsByTagName(qualifiedName: string)', doc: 'Returns an HTMLCollection of elements with the given tag name.' },
    { label: 'createElement', kind: 'Method', signature: 'createElement(tagName: string)', doc: 'Creates the HTML element specified by tagName.' },
    { label: 'createTextNode', kind: 'Method', signature: 'createTextNode(data: string)', doc: 'Creates a new Text node.' },
    { label: 'createDocumentFragment', kind: 'Method', signature: 'createDocumentFragment()', doc: 'Creates a new empty DocumentFragment.' },
    { label: 'addEventListener', kind: 'Method', signature: 'addEventListener(type, listener)', doc: 'Registers an event listener on the document.' },
    { label: 'removeEventListener', kind: 'Method', signature: 'removeEventListener(type, listener)', doc: 'Removes an event listener from the document.' },
    { label: 'write', kind: 'Method', signature: 'write(...text: string[])', doc: 'Writes a string of text to a document stream.' },
    { label: 'body', kind: 'Property', doc: 'Returns the <body> or <frameset> node of the current document.' },
    { label: 'head', kind: 'Property', doc: 'Returns the <head> element of the current document.' },
    { label: 'documentElement', kind: 'Property', doc: 'Returns the root Element (<html>) of the document.' },
    { label: 'title', kind: 'Property', doc: 'Gets or sets the title of the document.' },
    { label: 'cookie', kind: 'Property', doc: 'Gets or sets cookies associated with the current document.' },
    { label: 'forms', kind: 'Property', doc: 'Returns an HTMLCollection of all <form> elements in the document.' },
    { label: 'activeElement', kind: 'Property', doc: 'Returns the Element within the document that currently has focus.' },
    { label: 'readyState', kind: 'Property', doc: 'Describes the loading state of the document.' }
  ],
  window: [
    { label: 'addEventListener', kind: 'Method', signature: 'addEventListener(type, listener)', doc: 'Registers an event listener on the browser window.' },
    { label: 'removeEventListener', kind: 'Method', signature: 'removeEventListener(type, listener)', doc: 'Removes an event listener from the window.' },
    { label: 'alert', kind: 'Method', signature: 'alert(message?: any)', doc: 'Displays an alert dialog with an optional message.' },
    { label: 'confirm', kind: 'Method', signature: 'confirm(message?: string)', doc: 'Displays a modal dialog with OK and Cancel buttons.' },
    { label: 'prompt', kind: 'Method', signature: 'prompt(message?: string, defaultText?: string)', doc: 'Displays a dialog prompting the user for text input.' },
    { label: 'setTimeout', kind: 'Method', signature: 'setTimeout(handler, timeout?)', doc: 'Executes a function after a delay in milliseconds.' },
    { label: 'setInterval', kind: 'Method', signature: 'setInterval(handler, timeout?)', doc: 'Repeatedly calls a function with a fixed delay.' },
    { label: 'clearTimeout', kind: 'Method', signature: 'clearTimeout(id)', doc: 'Cancels a timeout previously established by setTimeout().' },
    { label: 'clearInterval', kind: 'Method', signature: 'clearInterval(id)', doc: 'Cancels an interval previously established by setInterval().' },
    { label: 'fetch', kind: 'Method', signature: 'fetch(input, init?)', doc: 'Starts the process of fetching a resource over the network.' },
    { label: 'getComputedStyle', kind: 'Method', signature: 'getComputedStyle(elt)', doc: 'Returns CSSStyleDeclaration with resolved styles for an element.' },
    { label: 'requestAnimationFrame', kind: 'Method', signature: 'requestAnimationFrame(callback)', doc: 'Schedules a callback before the next repaint.' },
    { label: 'localStorage', kind: 'Property', doc: 'Persistent key-value Storage object for the current origin.' },
    { label: 'sessionStorage', kind: 'Property', doc: 'Session-scoped key-value Storage object for the current origin.' },
    { label: 'location', kind: 'Property', doc: 'Location object with information about the current URL.' },
    { label: 'history', kind: 'Property', doc: 'History object for manipulating browser session history.' },
    { label: 'navigator', kind: 'Property', doc: 'Navigator object with browser state and identity.' },
    { label: 'innerWidth', kind: 'Property', doc: 'Interior width of the window in pixels.' },
    { label: 'innerHeight', kind: 'Property', doc: 'Interior height of the window in pixels.' },
    { label: 'document', kind: 'Property', doc: 'Reference to the DOM Document in this window.' }
  ],
  localStorage: [
    { label: 'getItem', kind: 'Method', signature: 'getItem(keyName: string)', doc: 'Returns the value associated with the given key.' },
    { label: 'setItem', kind: 'Method', signature: 'setItem(keyName: string, keyValue: string)', doc: 'Adds or updates the value for a key in storage.' },
    { label: 'removeItem', kind: 'Method', signature: 'removeItem(keyName: string)', doc: 'Removes the key and its value from storage.' },
    { label: 'clear', kind: 'Method', signature: 'clear()', doc: 'Clears all keys stored in localStorage.' },
    { label: 'key', kind: 'Method', signature: 'key(index: number)', doc: 'Returns the name of the nth key in storage.' },
    { label: 'length', kind: 'Property', doc: 'Number of data items stored.' }
  ],
  sessionStorage: [
    { label: 'getItem', kind: 'Method', signature: 'getItem(keyName: string)', doc: 'Returns the value associated with the given key.' },
    { label: 'setItem', kind: 'Method', signature: 'setItem(keyName: string, keyValue: string)', doc: 'Adds or updates the value for a key in session storage.' },
    { label: 'removeItem', kind: 'Method', signature: 'removeItem(keyName: string)', doc: 'Removes the key and its value from session storage.' },
    { label: 'clear', kind: 'Method', signature: 'clear()', doc: 'Clears all keys stored in sessionStorage.' },
    { label: 'key', kind: 'Method', signature: 'key(index: number)', doc: 'Returns the name of the nth key in session storage.' },
    { label: 'length', kind: 'Property', doc: 'Number of data items stored.' }
  ],
  classList: [
    { label: 'add', kind: 'Method', signature: 'add(...tokens: string[])', doc: 'Adds specified class values to the element.' },
    { label: 'remove', kind: 'Method', signature: 'remove(...tokens: string[])', doc: 'Removes specified class values from the element.' },
    { label: 'toggle', kind: 'Method', signature: 'toggle(token: string, force?: boolean)', doc: 'Toggles a class value on the element.' },
    { label: 'contains', kind: 'Method', signature: 'contains(token: string)', doc: 'Checks whether the class exists on the element.' },
    { label: 'replace', kind: 'Method', signature: 'replace(oldToken: string, newToken: string)', doc: 'Replaces an existing class with a new class.' }
  ],
  style: [
    { label: 'color', kind: 'Property', doc: 'Sets the foreground color of text.' },
    { label: 'backgroundColor', kind: 'Property', doc: 'Sets the background color of the element.' },
    { label: 'display', kind: 'Property', doc: 'Sets the display type (e.g., block, flex, grid, none).' },
    { label: 'visibility', kind: 'Property', doc: 'Shows or hides an element without changing layout.' },
    { label: 'width', kind: 'Property', doc: 'Sets the width of an element.' },
    { label: 'height', kind: 'Property', doc: 'Sets the height of an element.' },
    { label: 'margin', kind: 'Property', doc: 'Sets the margin area on all four sides.' },
    { label: 'padding', kind: 'Property', doc: 'Sets the padding area on all four sides.' },
    { label: 'border', kind: 'Property', doc: 'Sets an element border shorthand.' },
    { label: 'fontSize', kind: 'Property', doc: 'Sets the size of the font.' },
    { label: 'fontWeight', kind: 'Property', doc: 'Sets the weight (boldness) of the font.' },
    { label: 'textAlign', kind: 'Property', doc: 'Sets horizontal alignment of inline content.' },
    { label: 'opacity', kind: 'Property', doc: 'Sets the opacity level for an element.' },
    { label: 'transform', kind: 'Property', doc: 'Applies 2D/3D transformations to an element.' },
    { label: 'setProperty', kind: 'Method', signature: 'setProperty(propertyName: string, value: string)', doc: 'Sets a new value for a property on a CSS style declaration.' }
  ],
  body: [
    { label: 'appendChild', kind: 'Method', signature: 'appendChild(node)', doc: 'Appends a node as the last child of <body>.' },
    { label: 'append', kind: 'Method', signature: 'append(...nodes)', doc: 'Inserts nodes or strings after the last child of <body>.' },
    { label: 'prepend', kind: 'Method', signature: 'prepend(...nodes)', doc: 'Inserts nodes or strings before the first child of <body>.' },
    { label: 'classList', kind: 'Property', doc: 'DOMTokenList of CSS classes on <body>.' },
    { label: 'style', kind: 'Property', doc: 'Inline style declaration of <body>.' },
    { label: 'innerHTML', kind: 'Property', doc: 'HTML markup contained within <body>.' }
  ],
  location: [
    { label: 'href', kind: 'Property', doc: 'Entire URL string of the current location.' },
    { label: 'pathname', kind: 'Property', doc: 'Path portion of the URL.' },
    { label: 'search', kind: 'Property', doc: 'Query string beginning with `?`.' },
    { label: 'hash', kind: 'Property', doc: 'Fragment identifier beginning with `#`.' },
    { label: 'reload', kind: 'Method', signature: 'reload()', doc: 'Reloads the current URL.' },
    { label: 'assign', kind: 'Method', signature: 'assign(url: string)', doc: 'Loads the resource at the given URL.' }
  ],
  event: [
    { label: 'preventDefault', kind: 'Method', signature: 'preventDefault()', doc: 'Cancels the event if cancelable.' },
    { label: 'stopPropagation', kind: 'Method', signature: 'stopPropagation()', doc: 'Prevents further propagation of the current event.' },
    { label: 'target', kind: 'Property', doc: 'Reference to the object onto which the event was dispatched.' },
    { label: 'currentTarget', kind: 'Property', doc: 'Identifies the current target for the event.' },
    { label: 'key', kind: 'Property', doc: 'Key value represented by a keyboard event.' },
    { label: 'type', kind: 'Property', doc: 'Case-insensitive name identifying the type of the event.' }
  ],
  React: [
    { label: 'useState', kind: 'Function', signature: 'useState(initialState)', doc: 'React Hook: returns stateful value and setter function.' },
    { label: 'useEffect', kind: 'Function', signature: 'useEffect(effect, deps)', doc: 'React Hook: runs side effects after render.' },
    { label: 'useMemo', kind: 'Function', signature: 'useMemo(factory, deps)', doc: 'React Hook: memoizes a computed value.' },
    { label: 'useCallback', kind: 'Function', signature: 'useCallback(callback, deps)', doc: 'React Hook: memoizes a callback function.' },
    { label: 'useRef', kind: 'Function', signature: 'useRef(initialValue)', doc: 'React Hook: mutable ref object persisted across renders.' },
    { label: 'useContext', kind: 'Function', signature: 'useContext(context)', doc: 'React Hook: reads value from React Context.' },
    { label: 'useReducer', kind: 'Function', signature: 'useReducer(reducer, initialArg)', doc: 'React Hook: state management via reducer.' },
    { label: 'createElement', kind: 'Method', doc: 'Create and return a new React element.' }
  ]
};

export const JS_TS_INSTANCE_METHODS = [
  { label: 'push', kind: 'Method', doc: 'Appends elements to array and returns new length.' },
  { label: 'pop', kind: 'Method', doc: 'Removes and returns last element of array.' },
  { label: 'map', kind: 'Method', doc: 'Creates a new array populated with results of calling callback.' },
  { label: 'filter', kind: 'Method', doc: 'Creates a shallow copy filtered down to elements passing predicate.' },
  { label: 'reduce', kind: 'Method', doc: 'Executes reducer function on each element.' },
  { label: 'forEach', kind: 'Method', doc: 'Executes a provided function once per array element.' },
  { label: 'find', kind: 'Method', doc: 'Returns first element satisfying testing function.' },
  { label: 'some', kind: 'Method', doc: 'Tests whether at least one element passes predicate.' },
  { label: 'every', kind: 'Method', doc: 'Tests whether all elements pass predicate.' },
  { label: 'includes', kind: 'Method', doc: 'Determines whether array/string includes a certain value.' },
  { label: 'indexOf', kind: 'Method', doc: 'Returns first index at which element can be found.' },
  { label: 'slice', kind: 'Method', doc: 'Returns a shallow copy of a portion into a new array/string.' },
  { label: 'splice', kind: 'Method', doc: 'Changes array contents by removing or replacing elements.' },
  { label: 'join', kind: 'Method', doc: 'Joins all elements of an array into a string.' },
  { label: 'sort', kind: 'Method', doc: 'Sorts elements of an array in place.' },
  { label: 'reverse', kind: 'Method', doc: 'Reverses an array in place.' },
  { label: 'split', kind: 'Method', doc: 'Splits a String into an array of substrings.' },
  { label: 'trim', kind: 'Method', doc: 'Removes whitespace from both ends of a string.' },
  { label: 'replace', kind: 'Method', doc: 'Returns string with match replaced.' },
  { label: 'toLowerCase', kind: 'Method', doc: 'Returns string converted to lower case.' },
  { label: 'toUpperCase', kind: 'Method', doc: 'Returns string converted to upper case.' },
  { label: 'addEventListener', kind: 'Method', signature: 'addEventListener(type, listener)', doc: 'Attaches an event handler to element.' },
  { label: 'removeEventListener', kind: 'Method', signature: 'removeEventListener(type, listener)', doc: 'Removes an event handler from element.' },
  { label: 'preventDefault', kind: 'Method', doc: 'Cancels the event if cancelable.' },
  { label: 'stopPropagation', kind: 'Method', doc: 'Stops the bubbling of an event to parent elements.' },
  { label: 'getElementById', kind: 'Method', signature: 'getElementById(id: string)', doc: 'Returns element whose id matches.' },
  { label: 'querySelector', kind: 'Method', signature: 'querySelector(selectors: string)', doc: 'Returns first matching descendant Element.' },
  { label: 'querySelectorAll', kind: 'Method', signature: 'querySelectorAll(selectors: string)', doc: 'Returns all matching descendant Elements.' },
  { label: 'appendChild', kind: 'Method', signature: 'appendChild(node)', doc: 'Adds a node to the end of the list of children.' },
  { label: 'removeChild', kind: 'Method', signature: 'removeChild(child)', doc: 'Removes a child node from the DOM.' },
  { label: 'append', kind: 'Method', signature: 'append(...nodes)', doc: 'Inserts nodes or text after the last child.' },
  { label: 'prepend', kind: 'Method', signature: 'prepend(...nodes)', doc: 'Inserts nodes or text before the first child.' },
  { label: 'remove', kind: 'Method', signature: 'remove()', doc: 'Removes the element from the DOM.' },
  { label: 'setAttribute', kind: 'Method', signature: 'setAttribute(name: string, value: string)', doc: 'Sets the value of an attribute on the element.' },
  { label: 'getAttribute', kind: 'Method', signature: 'getAttribute(name: string)', doc: 'Returns the value of a specified attribute.' },
  { label: 'removeAttribute', kind: 'Method', signature: 'removeAttribute(name: string)', doc: 'Removes the specified attribute from an element.' },
  { label: 'closest', kind: 'Method', signature: 'closest(selectors: string)', doc: 'Traverses the element and parents until matching selector.' },
  { label: 'matches', kind: 'Method', signature: 'matches(selectors: string)', doc: 'Checks whether element matches the given CSS selector.' },
  { label: 'focus', kind: 'Method', signature: 'focus()', doc: 'Sets focus on the specified element.' },
  { label: 'blur', kind: 'Method', signature: 'blur()', doc: 'Removes keyboard focus from the current element.' },
  { label: 'click', kind: 'Method', signature: 'click()', doc: 'Simulates a mouse click on an element.' },
  { label: 'submit', kind: 'Method', signature: 'submit()', doc: 'Submits a <form> element.' },
  { label: 'reset', kind: 'Method', signature: 'reset()', doc: 'Restores a <form> element default values.' },
  { label: 'innerHTML', kind: 'Property', doc: 'Gets or sets the HTML markup contained within the element.' },
  { label: 'innerText', kind: 'Property', doc: 'Gets or sets the rendered text content of a node.' },
  { label: 'textContent', kind: 'Property', doc: 'Gets or sets the text content of the node and descendants.' },
  { label: 'value', kind: 'Property', doc: 'Gets or sets the current value of an input/select/textarea element.' },
  { label: 'checked', kind: 'Property', doc: 'Gets or sets checked state of a checkbox or radio input.' },
  { label: 'disabled', kind: 'Property', doc: 'Gets or sets whether a form control is disabled.' },
  { label: 'classList', kind: 'Property', doc: 'Live DOMTokenList of class attributes of the element.' },
  { label: 'className', kind: 'Property', doc: 'Gets or sets the value of the class attribute.' },
  { label: 'style', kind: 'Property', doc: 'Inline CSSStyleDeclaration object for the element.' },
  { label: 'dataset', kind: 'Property', doc: 'Read/write access to custom data-* attributes.' },
  { label: 'children', kind: 'Property', doc: 'Live HTMLCollection of child elements.' },
  { label: 'parentElement', kind: 'Property', doc: 'Returns the DOM node parent Element.' },
  { label: 'then', kind: 'Method', doc: 'Attaches callbacks for Promise resolution.' },
  { label: 'catch', kind: 'Method', doc: 'Attaches callback for Promise rejection.' }
];

export const JS_TS_GLOBALS = [
  { label: 'console.log', kind: 'Method', signature: 'console.log(...data)', doc: 'Log output to stdout / console.' },
  { label: 'document.getElementById', filterText: 'getElementById document.getElementById', kind: 'Method', allowCustomInsert: true, isSnippet: true, insert: 'document.getElementById($0)', signature: 'document.getElementById(id: string)', doc: 'DOM shortcut: returns the Element matching the given id.' },
  { label: 'document.querySelector', filterText: 'querySelector document.querySelector', kind: 'Method', allowCustomInsert: true, isSnippet: true, insert: 'document.querySelector($0)', signature: 'document.querySelector(selector: string)', doc: 'DOM shortcut: returns the first Element matching the CSS selector.' },
  { label: 'document.querySelectorAll', filterText: 'querySelectorAll document.querySelectorAll', kind: 'Method', allowCustomInsert: true, isSnippet: true, insert: 'document.querySelectorAll($0)', signature: 'document.querySelectorAll(selector: string)', doc: 'DOM shortcut: returns all Elements matching the CSS selector.' },
  { label: 'document.getElementsByClassName', filterText: 'getElementsByClassName document.getElementsByClassName', kind: 'Method', allowCustomInsert: true, isSnippet: true, insert: 'document.getElementsByClassName($0)', signature: 'document.getElementsByClassName(names: string)', doc: 'DOM shortcut: returns Elements with the given class name(s).' },
  { label: 'document.getElementsByTagName', filterText: 'getElementsByTagName document.getElementsByTagName', kind: 'Method', allowCustomInsert: true, isSnippet: true, insert: 'document.getElementsByTagName($0)', signature: 'document.getElementsByTagName(tagName: string)', doc: 'DOM shortcut: returns Elements with the given tag name.' },
  { label: 'document.createElement', filterText: 'createElement document.createElement', kind: 'Method', allowCustomInsert: true, isSnippet: true, insert: 'document.createElement($0)', signature: 'document.createElement(tagName: string)', doc: 'DOM shortcut: creates an HTML element of the specified tag.' },
  { label: 'document.addEventListener', filterText: 'addEventListener document.addEventListener DOMContentLoaded', kind: 'Method', allowCustomInsert: true, isSnippet: true, insert: 'document.addEventListener($0)', signature: 'document.addEventListener(type, listener)', doc: 'DOM shortcut: attaches an event listener to document.' },
  { label: 'getComputedStyle', kind: 'Function', signature: 'getComputedStyle(element)', doc: 'Gets resolved CSS style properties of an element.' },
  { label: 'alert', kind: 'Function', signature: 'alert(message?: any)', doc: 'Displays a browser alert dialog.' },
  { label: 'confirm', kind: 'Function', signature: 'confirm(message?: string)', doc: 'Displays a confirmation dialog.' },
  { label: 'prompt', kind: 'Function', signature: 'prompt(message?: string, defaultText?: string)', doc: 'Displays a prompt dialog for text input.' },
  { label: 'useState', kind: 'Function', signature: 'useState(initialState)', doc: 'React Hook: declare a state variable and setter.' },
  { label: 'useEffect', kind: 'Function', signature: 'useEffect(effect, deps)', doc: 'React Hook: perform side effects in function components.' },
  { label: 'useMemo', kind: 'Function', signature: 'useMemo(factory, deps)', doc: 'React Hook: memoize expensive computation.' },
  { label: 'useCallback', kind: 'Function', signature: 'useCallback(callback, deps)', doc: 'React Hook: memoize callback reference.' },
  { label: 'useRef', kind: 'Function', signature: 'useRef(initialValue)', doc: 'React Hook: create mutable ref container.' },
  { label: 'useContext', kind: 'Function', signature: 'useContext(context)', doc: 'React Hook: subscribe to React context.' },
  { label: 'useReducer', kind: 'Function', signature: 'useReducer(reducer, initialState)', doc: 'React Hook: manage complex state transitions.' },
  { label: 'fetch', kind: 'Function', signature: 'fetch(input, init?)', doc: 'Starts the process of fetching a resource.' },
  { label: 'parseInt', kind: 'Function', signature: 'parseInt(string, radix?)', doc: 'Parses a string argument and returns an integer.' },
  { label: 'parseFloat', kind: 'Function', signature: 'parseFloat(string)', doc: 'Parses an argument and returns a floating point number.' },
  { label: 'isNaN', kind: 'Function', doc: 'Determines whether a value is NaN.' },
  { label: 'setTimeout', kind: 'Function', signature: 'setTimeout(handler, timeout?)', doc: 'Schedules execution of a callback after timeout ms.' },
  { label: 'setInterval', kind: 'Function', doc: 'Repeatedly calls a function with fixed time delay.' },
  { label: 'clearTimeout', kind: 'Function', doc: 'Cancels a timeout established by setTimeout().' },
  { label: 'clearInterval', kind: 'Function', doc: 'Cancels a timed, repeating action established by setInterval().' },
  { label: 'console', kind: 'Variable', doc: 'Console debugging object.' },
  { label: 'Math', kind: 'Variable', doc: 'Built-in Math namespace.' },
  { label: 'JSON', kind: 'Variable', doc: 'Built-in JSON namespace.' },
  { label: 'document', kind: 'Variable', doc: 'DOM Document interface.' },
  { label: 'window', kind: 'Variable', doc: 'Browser Window global object.' },
  { label: 'localStorage', kind: 'Variable', doc: 'Persistent browser Storage for current origin.' },
  { label: 'sessionStorage', kind: 'Variable', doc: 'Session-scoped browser Storage for current origin.' },
  { label: 'navigator', kind: 'Variable', doc: 'Browser Navigator interface.' },
  { label: 'location', kind: 'Variable', doc: 'Current page URL Location object.' }
];

export const JS_TS_SUPPLEMENTAL = [];

// =============================================================================
// SQL
// =============================================================================
export const SQL_KEYWORDS = [
  'SELECT', 'FROM', 'WHERE', 'INSERT INTO', 'VALUES', 'UPDATE', 'SET', 'DELETE FROM',
  'CREATE TABLE', 'CREATE INDEX', 'ALTER TABLE', 'DROP TABLE', 'PRIMARY KEY', 'FOREIGN KEY',
  'REFERENCES', 'UNIQUE', 'NOT NULL', 'DEFAULT', 'CHECK', 'AUTO_INCREMENT', 'SERIAL', 'AUTOINCREMENT',
  'JOIN', 'INNER JOIN', 'LEFT JOIN', 'RIGHT JOIN', 'FULL OUTER JOIN', 'CROSS JOIN', 'ON', 'USING',
  'GROUP BY', 'HAVING', 'ORDER BY', 'ASC', 'DESC', 'LIMIT', 'OFFSET', 'FETCH FIRST',
  'DISTINCT', 'AS', 'WITH', 'UNION', 'UNION ALL', 'INTERSECT', 'EXCEPT',
  'CASE', 'WHEN', 'THEN', 'ELSE', 'END', 'LIKE', 'ILIKE', 'IN', 'EXISTS', 'BETWEEN',
  'AND', 'OR', 'NOT', 'NULL', 'IS NULL', 'IS NOT NULL', 'OVER', 'PARTITION BY', 'ROWS BETWEEN'
];

export const SQL_FUNCTIONS = [
  { label: 'COUNT', signature: 'COUNT(expression)', doc: 'Returns the number of input rows.' },
  { label: 'SUM', signature: 'SUM(expression)', doc: 'Returns the sum of non-null values.' },
  { label: 'AVG', signature: 'AVG(expression)', doc: 'Returns the average (arithmetic mean) of non-null values.' },
  { label: 'MIN', signature: 'MIN(expression)', doc: 'Returns the minimum non-null value.' },
  { label: 'MAX', signature: 'MAX(expression)', doc: 'Returns the maximum non-null value.' },
  { label: 'COALESCE', signature: 'COALESCE(value1, value2, ...)', doc: 'Returns the first non-null argument.' },
  { label: 'NULLIF', signature: 'NULLIF(a, b)', doc: 'Returns NULL if a equals b, otherwise a.' },
  { label: 'CAST', signature: 'CAST(expr AS type)', doc: 'Converts expr to target data type.' },
  { label: 'ROW_NUMBER', signature: 'ROW_NUMBER() OVER (...)', doc: 'Sequential row number within partition.' },
  { label: 'RANK', signature: 'RANK() OVER (...)', doc: 'Rank within partition with gaps for ties.' },
  { label: 'DENSE_RANK', signature: 'DENSE_RANK() OVER (...)', doc: 'Rank within partition without gaps.' },
  { label: 'LAG', signature: 'LAG(value, offset[, default]) OVER (...)', doc: 'Accesses value from a previous row in the partition.' },
  { label: 'LEAD', signature: 'LEAD(value, offset[, default]) OVER (...)', doc: 'Accesses value from a subsequent row in the partition.' },
  { label: 'LOWER', doc: 'Converts string to lowercase.' },
  { label: 'UPPER', doc: 'Converts string to uppercase.' },
  { label: 'TRIM', doc: 'Removes leading and trailing spaces.' },
  { label: 'SUBSTRING', doc: 'Extracts substring.' },
  { label: 'CONCAT', doc: 'Concatenates two or more strings.' },
  { label: 'ROUND', doc: 'Rounds number to specified decimals.' },
  { label: 'DATE_TRUNC', doc: 'Truncates date/timestamp to specified precision.' },
  { label: 'EXTRACT', doc: 'Extracts subfield from date/time.' }
];

export const SQL_SNIPPETS = [];

// =============================================================================
// GO
// =============================================================================
export const GO_PACKAGES = {
  fmt: [
    { label: 'Println', kind: 'Function', signature: 'func Println(a ...any) (n int, err error)', doc: 'Formats and writes to standard output with newline.' },
    { label: 'Printf', kind: 'Function', signature: 'func Printf(format string, a ...any) (n int, err error)', doc: 'Formats according to format specifier and writes to stdout.' },
    { label: 'Sprintf', kind: 'Function', signature: 'func Sprintf(format string, a ...any) string', doc: 'Formats according to format specifier and returns string.' },
    { label: 'Scan', kind: 'Function', doc: 'Scans text read from standard input.' },
    { label: 'Scanln', kind: 'Function', doc: 'Scans text stopping at a newline.' },
    { label: 'Errorf', kind: 'Function', doc: 'Formats according to format specifier and returns an error.' }
  ],
  strings: [
    { label: 'Split', kind: 'Function', doc: 'Slices s into all substrings separated by sep.' },
    { label: 'Join', kind: 'Function', doc: 'Concatenates elements of slice into a single string.' },
    { label: 'Contains', kind: 'Function', doc: 'Reports whether substr is within s.' },
    { label: 'HasPrefix', kind: 'Function', doc: 'Tests whether s begins with prefix.' },
    { label: 'HasSuffix', kind: 'Function', doc: 'Tests whether s ends with suffix.' },
    { label: 'TrimSpace', kind: 'Function', doc: 'Returns a slice of s with all leading and trailing white space removed.' },
    { label: 'ReplaceAll', kind: 'Function', doc: 'Returns a copy of s with all non-overlapping instances of old replaced.' },
    { label: 'ToLower', kind: 'Function', doc: 'Returns s with all Unicode letters mapped to lower case.' },
    { label: 'ToUpper', kind: 'Function', doc: 'Returns s with all Unicode letters mapped to upper case.' },
    { label: 'Builder', kind: 'Class', doc: 'Efficiently builds strings using Write methods.' }
  ],
  strconv: [
    { label: 'Atoi', kind: 'Function', doc: 'Convert string to int.' },
    { label: 'Itoa', kind: 'Function', doc: 'Convert int to string.' },
    { label: 'ParseInt', kind: 'Function', doc: 'Interprets string s in the given base and bit size.' },
    { label: 'ParseFloat', kind: 'Function', doc: 'Converts string s to floating-point number.' }
  ],
  sort: [
    { label: 'Ints', kind: 'Function', doc: 'Sorts a slice of ints in increasing order.' },
    { label: 'Strings', kind: 'Function', doc: 'Sorts a slice of strings in increasing order.' },
    { label: 'Slice', kind: 'Function', doc: 'Sorts slice x given the provided less function.' },
    { label: 'SearchInts', kind: 'Function', doc: 'Searches for x in a sorted slice of ints.' }
  ],
  slices: [
    { label: 'Sort', kind: 'Function', doc: 'Sorts a slice of any ordered type in ascending order.' },
    { label: 'SortFunc', kind: 'Function', doc: 'Sorts slice using comparison function.' },
    { label: 'Reverse', kind: 'Function', doc: 'Reverses elements of slice in place.' },
    { label: 'Contains', kind: 'Function', doc: 'Reports whether v is present in s.' }
  ],
  math: [
    { label: 'Max', kind: 'Function', doc: 'Returns the larger of x or y (float64).' },
    { label: 'Min', kind: 'Function', doc: 'Returns the smaller of x or y (float64).' },
    { label: 'Abs', kind: 'Function', doc: 'Returns the absolute value of x (float64).' },
    { label: 'Sqrt', kind: 'Function', doc: 'Returns the square root of x.' },
    { label: 'Pow', kind: 'Function', doc: 'Returns x**y.' },
    { label: 'MaxInt', kind: 'Constant', doc: 'Maximum value for int.' },
    { label: 'MinInt', kind: 'Constant', doc: 'Minimum value for int.' }
  ],
  os: [
    { label: 'Stdin', kind: 'Variable', doc: 'Standard input file descriptor.' },
    { label: 'Stdout', kind: 'Variable', doc: 'Standard output file descriptor.' },
    { label: 'ReadFile', kind: 'Function', doc: 'Reads the named file and returns its contents.' },
    { label: 'WriteFile', kind: 'Function', doc: 'Writes data to the named file.' },
    { label: 'Exit', kind: 'Function', doc: 'Causes current program to exit with given status code.' },
    { label: 'Getenv', kind: 'Function', doc: 'Retrieves value of environment variable.' }
  ],
  bufio: [
    { label: 'NewReader', kind: 'Function', doc: 'Returns a new Reader whose buffer has default size.' },
    { label: 'NewScanner', kind: 'Function', doc: 'Returns a new Scanner to read from r.' },
    { label: 'NewWriter', kind: 'Function', doc: 'Returns a new Writer whose buffer has default size.' }
  ],
  json: [
    { label: 'Marshal', kind: 'Function', doc: 'Returns the JSON encoding of v.' },
    { label: 'Unmarshal', kind: 'Function', doc: 'Parses the JSON-encoded data and stores in v.' }
  ],
  sync: [
    { label: 'WaitGroup', kind: 'Class', doc: 'Waits for a collection of goroutines to finish.' },
    { label: 'Mutex', kind: 'Class', doc: 'Mutual exclusion lock.' }
  ]
};

export const GO_BUILTINS = [
  { label: 'make', kind: 'Function', signature: 'func make(t Type, size ...IntegerType) Type', doc: 'Allocates and initializes a slice, map, or chan.' },
  { label: 'append', kind: 'Function', signature: 'func append(slice []Type, elems ...Type) []Type', doc: 'Appends elements to the end of a slice.' },
  { label: 'len', kind: 'Function', signature: 'func len(v Type) int', doc: 'Returns the length of v.' },
  { label: 'cap', kind: 'Function', signature: 'func cap(v Type) int', doc: 'Returns the capacity of v.' },
  { label: 'copy', kind: 'Function', doc: 'Copies elements from src slice into dst slice.' },
  { label: 'delete', kind: 'Function', doc: 'Deletes element with specified key from map.' },
  { label: 'min', kind: 'Function', doc: 'Returns smallest value (Go 1.21+).' },
  { label: 'max', kind: 'Function', doc: 'Returns largest value (Go 1.21+).' },
  { label: 'clear', kind: 'Function', doc: 'Deletes all elements from map or zeroes slice (Go 1.21+).' },
  { label: 'panic', kind: 'Function', doc: 'Stops normal execution of current goroutine.' },
  { label: 'fmt.Println', kind: 'Function', doc: 'Formats and writes to stdout with newline.' },
  { label: 'fmt.Printf', kind: 'Function', doc: 'Formatted print to stdout.' }
];

export const GO_KEYWORDS = [
  'break', 'case', 'chan', 'const', 'continue', 'default', 'defer', 'else',
  'fallthrough', 'for', 'func', 'go', 'goto', 'if', 'import', 'interface',
  'map', 'package', 'range', 'return', 'select', 'struct', 'switch', 'type',
  'var', 'true', 'false', 'nil', 'iota', 'int', 'int64', 'float64', 'string', 'bool', 'byte', 'rune', 'error'
];

export const GO_SNIPPETS = [];

// =============================================================================
// RUST
// =============================================================================
export const RUST_METHODS = [
  { label: 'iter', kind: 'Method', doc: 'Returns an iterator over references.' },
  { label: 'into_iter', kind: 'Method', doc: 'Consumes collection and returns owned iterator.' },
  { label: 'iter_mut', kind: 'Method', doc: 'Returns an iterator over mutable references.' },
  { label: 'map', kind: 'Method', doc: 'Transforms each item in iterator.' },
  { label: 'filter', kind: 'Method', doc: 'Yields items matching predicate.' },
  { label: 'collect', kind: 'Method', doc: 'Transforms iterator into a collection.' },
  { label: 'fold', kind: 'Method', doc: 'Folds every element into an accumulator.' },
  { label: 'enumerate', kind: 'Method', doc: 'Yields (index, value) pairs.' },
  { label: 'zip', kind: 'Method', doc: 'Zips up two iterators into pairs.' },
  { label: 'push', kind: 'Method', doc: 'Appends element to Vec or String.' },
  { label: 'pop', kind: 'Method', doc: 'Removes and returns last element as Option.' },
  { label: 'len', kind: 'Method', doc: 'Returns number of elements.' },
  { label: 'is_empty', kind: 'Method', doc: 'Returns true if length is 0.' },
  { label: 'contains', kind: 'Method', doc: 'Returns true if collection contains item.' },
  { label: 'insert', kind: 'Method', doc: 'Inserts key-value pair or element.' },
  { label: 'get', kind: 'Method', doc: 'Returns Option reference to value.' },
  { label: 'entry', kind: 'Method', doc: 'Gets entry in HashMap/BTreeMap for in-place manipulation.' },
  { label: 'sort', kind: 'Method', doc: 'Sorts slice in ascending order.' },
  { label: 'sort_unstable', kind: 'Method', doc: 'Fast unstable sort.' },
  { label: 'reverse', kind: 'Method', doc: 'Reverses order of elements in slice.' },
  { label: 'unwrap', kind: 'Method', doc: 'Returns contained Some/Ok value or panics.' },
  { label: 'unwrap_or', kind: 'Method', doc: 'Returns contained value or provided default.' },
  { label: 'expect', kind: 'Method', doc: 'Unwraps with custom panic message.' },
  { label: 'clone', kind: 'Method', doc: 'Returns a duplicate of the value.' },
  { label: 'to_string', kind: 'Method', doc: 'Converts value to owned String.' },
  { label: 'parse', kind: 'Method', doc: 'Parses string slice into another type.' },
  { label: 'trim', kind: 'Method', doc: 'Returns string slice with leading and trailing whitespace removed.' },
  { label: 'split_whitespace', kind: 'Method', doc: 'Splits string slice by whitespace.' },
  { label: 'chars', kind: 'Method', doc: 'Returns iterator over chars of a string slice.' },
  { label: 'bytes', kind: 'Method', doc: 'Returns iterator over bytes of a string slice.' }
];

export const RUST_BUILTINS = [
  { label: 'println!', kind: 'Function', signature: 'println!(fmt, ...)', doc: 'Prints to standard output, with a newline.' },
  { label: 'print!', kind: 'Function', doc: 'Prints to standard output.' },
  { label: 'eprintln!', kind: 'Function', doc: 'Prints to standard error, with a newline.' },
  { label: 'format!', kind: 'Function', doc: 'Creates a String using interpolation of runtime expressions.' },
  { label: 'vec!', kind: 'Function', doc: 'Creates a Vec containing the arguments.' },
  { label: 'panic!', kind: 'Function', doc: 'Panics the current thread.' },
  { label: 'assert_eq!', kind: 'Function', doc: 'Asserts that two expressions are equal.' },
  { label: 'Vec::new', kind: 'Function', doc: 'Constructs a new, empty Vec<T>.' },
  { label: 'Vec::with_capacity', kind: 'Function', doc: 'Constructs a new, empty Vec<T> with at least the specified capacity.' },
  { label: 'String::new', kind: 'Function', doc: 'Creates a new empty String.' },
  { label: 'String::from', kind: 'Function', doc: 'Converts &str into String.' },
  { label: 'HashMap::new', kind: 'Function', doc: 'Creates an empty HashMap.' },
  { label: 'HashSet::new', kind: 'Function', doc: 'Creates an empty HashSet.' },
  { label: 'VecDeque::new', kind: 'Function', doc: 'Creates an empty deque.' },
  { label: 'BinaryHeap::new', kind: 'Function', doc: 'Creates an empty BinaryHeap (max-heap).' }
];

export const RUST_KEYWORDS = [
  'as', 'async', 'await', 'break', 'const', 'continue', 'crate', 'dyn', 'else',
  'enum', 'extern', 'false', 'fn', 'for', 'if', 'impl', 'in', 'let', 'loop',
  'match', 'mod', 'move', 'mut', 'pub', 'ref', 'return', 'self', 'Self',
  'static', 'struct', 'super', 'trait', 'true', 'type', 'unsafe', 'use', 'where', 'while',
  'i32', 'i64', 'u32', 'u64', 'usize', 'isize', 'f64', 'bool', 'char', 'str', 'String', 'Vec', 'Option', 'Result', 'Some', 'None', 'Ok', 'Err'
];

export const RUST_SNIPPETS = [];

// =============================================================================
// PHP
// =============================================================================
export const PHP_BUILTINS = [
  { label: 'echo', kind: 'Keyword', doc: 'Output one or more strings' },
  { label: 'print_r', kind: 'Function', signature: 'print_r(mixed $value, bool $return = false)', doc: 'Prints human-readable information about a variable' },
  { label: 'var_dump', kind: 'Function', signature: 'var_dump(mixed ...$values)', doc: 'Dumps information about a variable' },
  { label: 'isset', kind: 'Function', doc: 'Determine if a variable is declared and is different than null' },
  { label: 'empty', kind: 'Function', doc: 'Determine whether a variable is empty' },
  { label: 'count', kind: 'Function', signature: 'count(Countable|array $value)', doc: 'Counts all elements in an array or Countable object' },
  { label: 'array_push', kind: 'Function', doc: 'Push one or more elements onto the end of array' },
  { label: 'array_pop', kind: 'Function', doc: 'Pop the element off the end of array' },
  { label: 'array_map', kind: 'Function', doc: 'Applies the callback to the elements of the given arrays' },
  { label: 'array_filter', kind: 'Function', doc: 'Filters elements of an array using a callback function' },
  { label: 'array_reduce', kind: 'Function', doc: 'Iteratively reduce array to a single value' },
  { label: 'array_merge', kind: 'Function', doc: 'Merge one or more arrays' },
  { label: 'array_keys', kind: 'Function', doc: 'Return all the keys of an array' },
  { label: 'array_values', kind: 'Function', doc: 'Return all the values of an array' },
  { label: 'in_array', kind: 'Function', doc: 'Checks if a value exists in an array' },
  { label: 'array_key_exists', kind: 'Function', doc: 'Checks if the given key or index exists in the array' },
  { label: 'sort', kind: 'Function', doc: 'Sort an array in ascending order' },
  { label: 'usort', kind: 'Function', doc: 'Sort an array by values using a user-defined comparison function' },
  { label: 'explode', kind: 'Function', doc: 'Split a string by a string' },
  { label: 'implode', kind: 'Function', doc: 'Join array elements with a string' },
  { label: 'strlen', kind: 'Function', doc: 'Get string length' },
  { label: 'substr', kind: 'Function', doc: 'Return part of a string' },
  { label: 'strpos', kind: 'Function', doc: 'Find position of first occurrence of substring' },
  { label: 'str_replace', kind: 'Function', doc: 'Replace all occurrences of the search string' },
  { label: 'str_contains', kind: 'Function', doc: 'Determine if a string contains a given substring' },
  { label: 'trim', kind: 'Function', doc: 'Strip whitespace from the beginning and end of a string' },
  { label: 'strtolower', kind: 'Function', doc: 'Make a string lowercase' },
  { label: 'strtoupper', kind: 'Function', doc: 'Make a string uppercase' },
  { label: 'json_encode', kind: 'Function', doc: 'Returns the JSON representation of a value' },
  { label: 'json_decode', kind: 'Function', doc: 'Decodes a JSON string' },
  { label: 'preg_match', kind: 'Function', doc: 'Perform a regular expression match' }
];

export const PHP_SNIPPETS = [];

// =============================================================================
// RUBY
// =============================================================================
export const RUBY_ITEMS = [
  { label: 'puts', kind: 'Function', doc: 'Prints string to stdout with newline' },
  { label: 'print', kind: 'Function', doc: 'Prints string to stdout without newline' },
  { label: 'p', kind: 'Function', doc: 'Inspects and prints object' },
  { label: 'gets.chomp', kind: 'Function', noParens: true, doc: 'Read line from stdin without trailing newline' },
  { label: 'each', kind: 'Method', noParens: true, doc: 'Ruby each iterator block' },
  { label: 'map', kind: 'Method', noParens: true, doc: 'Transform elements into new array' },
  { label: 'select', kind: 'Method', noParens: true, doc: 'Filter elements matching block' },
  { label: 'reject', kind: 'Method', noParens: true, doc: 'Filter elements not matching block' },
  { label: 'reduce', kind: 'Method', noParens: true, doc: 'Reduce collection using accumulator' },
  { label: 'each_with_index', kind: 'Method', noParens: true, doc: 'Iterate with element and index' },
  { label: 'sort_by', kind: 'Method', noParens: true, doc: 'Sort by key expression' },
  { label: 'group_by', kind: 'Method', noParens: true, doc: 'Group into Hash by block result' },
  { label: 'any?', kind: 'Method', doc: 'Check if any element satisfies condition' },
  { label: 'all?', kind: 'Method', doc: 'Check if all elements satisfy condition' },
  { label: 'include?', kind: 'Method', doc: 'Check membership' },
  { label: 'empty?', kind: 'Method', doc: 'Check if empty' },
  { label: 'length', kind: 'Method', noParens: true, doc: 'Length of string or collection' },
  { label: 'split', kind: 'Method', doc: 'Split string into array' },
  { label: 'join', kind: 'Method', doc: 'Join array elements into string' },
  { label: 'to_i', kind: 'Method', noParens: true, doc: 'Convert to Integer' },
  { label: 'to_f', kind: 'Method', noParens: true, doc: 'Convert to Float' },
  { label: 'to_s', kind: 'Method', noParens: true, doc: 'Convert to String' }
];

// =============================================================================
// R
// =============================================================================
export const R_ITEMS = [
  { label: 'c', kind: 'Function', signature: 'c(...)', doc: 'Combine values into a vector or list' },
  { label: 'list', kind: 'Function', doc: 'Construct a list' },
  { label: 'data.frame', kind: 'Function', signature: 'data.frame(..., row.names = NULL)', doc: 'Create data frame' },
  { label: 'matrix', kind: 'Function', doc: 'Create a matrix from data' },
  { label: 'factor', kind: 'Function', doc: 'Encode vector as a factor (category)' },
  { label: 'seq', kind: 'Function', doc: 'Sequence generation' },
  { label: 'rep', kind: 'Function', doc: 'Replicate elements of vectors and lists' },
  { label: 'length', kind: 'Function', doc: 'Length of an object' },
  { label: 'nrow', kind: 'Function', doc: 'Number of rows' },
  { label: 'ncol', kind: 'Function', doc: 'Number of columns' },
  { label: 'dim', kind: 'Function', doc: 'Dimensions of an object' },
  { label: 'head', kind: 'Function', doc: 'Return first parts of an object' },
  { label: 'tail', kind: 'Function', doc: 'Return last parts of an object' },
  { label: 'str', kind: 'Function', doc: 'Compactly display structure of an R object' },
  { label: 'summary', kind: 'Function', signature: 'summary(object)', doc: 'Object summaries' },
  { label: 'mean', kind: 'Function', signature: 'mean(x, trim = 0, na.rm = FALSE)', doc: 'Arithmetic mean' },
  { label: 'median', kind: 'Function', doc: 'Median value' },
  { label: 'sd', kind: 'Function', doc: 'Standard deviation' },
  { label: 'var', kind: 'Function', doc: 'Variance' },
  { label: 'sum', kind: 'Function', doc: 'Sum of vector elements' },
  { label: 'min', kind: 'Function', doc: 'Minimum value' },
  { label: 'max', kind: 'Function', doc: 'Maximum value' },
  { label: 'cor', kind: 'Function', doc: 'Correlation between x and y' },
  { label: 'read.csv', kind: 'Function', signature: 'read.csv(file, header = TRUE, sep = ",")', doc: 'Read CSV into data frame' },
  { label: 'write.csv', kind: 'Function', doc: 'Write data frame to CSV' },
  { label: 'subset', kind: 'Function', doc: 'Subsetting vectors, matrices and data frames' },
  { label: 'apply', kind: 'Function', doc: 'Apply functions over array margins' },
  { label: 'lapply', kind: 'Function', doc: 'Apply a function over a list or vector (returns list)' },
  { label: 'sapply', kind: 'Function', doc: 'Apply a function over a list or vector (simplified)' },
  { label: 'ifelse', kind: 'Function', doc: 'Conditional element selection' },
  { label: 'na.omit', kind: 'Function', doc: 'Handle missing values by omitting NAs' },
  { label: 'table', kind: 'Function', doc: 'Cross tabulation and table creation' },
  { label: 'plot', kind: 'Function', signature: 'plot(x, y, ...)', doc: 'Generic X-Y plotting' },
  { label: 'hist', kind: 'Function', doc: 'Histogram' },
  { label: 'boxplot', kind: 'Function', doc: 'Box plots' },
  { label: 'lm', kind: 'Function', signature: 'lm(formula, data)', doc: 'Fit linear models' },
  { label: 'glm', kind: 'Function', doc: 'Fit generalized linear models' },
  { label: 'predict', kind: 'Function', doc: 'Model predictions' },
  { label: 't.test', kind: 'Function', doc: 'Student t-test' },
  { label: 'library', kind: 'Function', doc: 'Load and attach add-on package' },
  { label: 'ggplot', kind: 'Function', doc: 'Create a new ggplot' }
];

// =============================================================================
// SHELL / BASH
// =============================================================================
export const SHELL_ITEMS = [
  { label: 'echo', kind: 'Function', doc: 'Print message to stdout' },
  { label: 'printf', kind: 'Function', doc: 'Format and print data' },
  { label: 'read', kind: 'Function', doc: 'Read line from stdin' },
  { label: 'grep', kind: 'Function', doc: 'Search file for lines matching regex' },
  { label: 'awk', kind: 'Function', doc: 'Pattern scanning and processing language' },
  { label: 'sed', kind: 'Function', doc: 'Stream editor for filtering and transforming text' },
  { label: 'cut', kind: 'Function', doc: 'Remove sections from each line of files' },
  { label: 'sort', kind: 'Function', doc: 'Sort lines of text files' },
  { label: 'uniq', kind: 'Function', doc: 'Report or omit repeated lines' },
  { label: 'wc', kind: 'Function', doc: 'Print newline, word, and byte counts' },
  { label: 'tr', kind: 'Function', doc: 'Translate or delete characters' },
  { label: 'find', kind: 'Function', doc: 'Search for files in a directory hierarchy' },
  { label: 'xargs', kind: 'Function', doc: 'Build and execute command lines from standard input' },
  { label: 'head', kind: 'Function', doc: 'Output the first part of files' },
  { label: 'tail', kind: 'Function', doc: 'Output the last part of files' },
  { label: 'cat', kind: 'Function', doc: 'Concatenate files and print on stdout' },
  { label: 'mkdir', kind: 'Function', doc: 'Make directories' },
  { label: 'chmod', kind: 'Function', doc: 'Change file mode bits' },
  { label: 'export', kind: 'Keyword', doc: 'Set environment variable' },
  { label: 'local', kind: 'Keyword', doc: 'Declare local variable inside function' }
];

// =============================================================================
// SIGNATURES LOOKUP FOR NON-PYTHON/C/CPP LANGUAGES
// =============================================================================
export const OTHER_LANG_SIGNATURES = (() => {
  const map = {
    java: {},
    sql: {},
    go: {},
    rust: {},
    php: {},
    r: {}
  };
  for (const [cls, members] of Object.entries(JAVA_CLASS_MEMBERS)) {
    for (const m of members) {
      if (m.signature) {
        map.java[`${cls}.${m.label}`] = { signature: m.signature, doc: m.doc };
        if (!map.java[m.label]) map.java[m.label] = { signature: m.signature, doc: m.doc };
      }
    }
  }
  for (const f of SQL_FUNCTIONS) {
    if (f.signature) map.sql[f.label] = { signature: f.signature, doc: f.doc };
  }
  for (const [pkg, items] of Object.entries(GO_PACKAGES)) {
    for (const item of items) {
      if (item.signature) {
        map.go[`${pkg}.${item.label}`] = { signature: item.signature, doc: item.doc };
        if (!map.go[item.label]) map.go[item.label] = { signature: item.signature, doc: item.doc };
      }
    }
  }
  for (const b of GO_BUILTINS) {
    if (b.signature) map.go[b.label] = { signature: b.signature, doc: b.doc };
  }
  for (const b of RUST_BUILTINS) {
    if (b.signature) map.rust[b.label] = { signature: b.signature, doc: b.doc };
  }
  for (const b of PHP_BUILTINS) {
    if (b.signature) map.php[b.label] = { signature: b.signature, doc: b.doc };
  }
  for (const item of R_ITEMS) {
    if (item.signature) map.r[item.label] = { signature: item.signature, doc: item.doc };
  }
  return map;
})();
