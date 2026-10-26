#import "build/omr.typ": *

#show: exam.with(
  course: "CP1 — Computer Programming 1",
  title: "Midterm Exam · Fall 2026",
  short: "CP1 Midterm",
  course-code: "CP1",
  term-code: "F26",
  exam-code: "M",
)

= Theory questions

#question("Variables", max: 1, weight: 2)[
  Which of the following is _not_ a valid variable name in Python? Mark one.
  #choices([`Price`], [`my_score`], correct[`2nd_place`], [`_count`])
  #note[A variable name cannot start with a digit.]
]

#question("Expressions", max: 8, weight: 8)[
  An expression is any piece of code that evaluates to a value. A statement is an instruction that
  Python executes to perform an action; unlike an expression, it does not produce a value.
  Next to each line, write whether it is an expression or a statement.
  For expressions, also write the data type.
  + `7/2` #blank[expression, float]
  + `x = 10 - 4` #blank[statement]
  + `min([8,3,5])` #blank[expression, int]
  + `if b != 0:` #blank[statement]
  + `"7"+"1"` #blank[expression, str]
  + `b <= 2+6` #blank[expression, bool]
  + `3*5` #blank[expression, int]
  + `y = 2 or len("abc") == 3` #blank[statement]
]

#question("Types and casting")[
  #part(max: 1, weight: 2)[
    Which of the following is _not_ a Python data type? Mark one.
    #choices([`int`], [`float`], correct[`num`], [`str`], [`bool`])
    #note[Python has no `num` type: numbers are `int` or `float`.]
  ]
  #part(max: 1, weight: 2)[
    Consider the line `age = input("How old are you? ")`.
    What is the data type of `age`, even if the user types `20`?
    #answer(lines: 1)[`str`: `input()` always returns a string.]
  ]
  #part(max: 2, weight: 3)[
    Explain the meaning of the expression "type casting" and give an example in Python.
    #answer(lines: 2)[Converting a value from one data type to another, e.g. `int("20")` gives the
    integer `20`; `str(5)` gives the string `"5"`.]
  ]
]

#question("Working with lists")[
  Consider the list `nums = [10, 20, 30, 40]`.
  #part(max: 5, weight: 5)[
    Write the value of each of the following expressions.
    + `nums[0]` #blank[10]
    + `nums[-1]` #blank[40]
    + `nums[1:3]` #blank[[20, 30]]
    + `nums + [50, 60]` #blank[[10, 20, 30, 40, 50, 60]]
    + `len(nums)` #blank[4]
  ]
  #part(max: 1, weight: 2)[
    What does "list slicing" mean?
    #answer(lines: 1)[Extracting a part of a list with `list[start:end]`; the element at `end` is
    not included.]
  ]
  #part(max: 1, weight: 2)[
    What does `nums` contain after running `nums.append(50)`?
    #answer(lines: 1)[`[10, 20, 30, 40, 50]`]
  ]
  #part(max: 1, weight: 2)[
    How is a tuple different from a list?
    #answer(lines: 1)[A tuple is immutable (it cannot be changed after it is created) and is written
    with parentheses `( )`.]
  ]
  #part(max: 1, weight: 2)[
    Define a list `letters` containing the first 5 lowercase letters of the alphabet as strings.
    #answer(lines: 1)[`letters = ["a", "b", "c", "d", "e"]`]
  ]
]

#question("Errors and tracebacks")[
  A traceback is a report that Python prints when it encounters an error while running a program.
  #part(max: 8, weight: 4)[
    What information does a traceback contain? Mark all that apply.
    #checkboxes(correct[the file name], correct[the line number], [the Python version],
      correct[the line of code], [today's date], [an apology from Python], correct[the type of error],
      correct[a description of the error])
  ]
  #part(max: 1, weight: 2)[
    When do you get a `NameError`?
    #answer(lines: 1)[When you use a name (variable or function) that has not been defined, e.g.
    because it is misspelled.]
  ]
  #part(max: 1, weight: 2)[
    What kind of error do you get when running `1 + "2"`? Why?
    #answer(lines: 1)[`TypeError`: Python cannot add an `int` and a `str`.]
  ]
]

#question("Conditionals")[
  #part(max: 2, weight: 3)[
    The lines of the following program are in the wrong order. Write the line numbers in the correct
    order so that the program prints `Hot`, `Mild` or `Cold` depending on the temperature. Use each
    line exactly once.
    #listing[
      ```python
      else:
          print("Cold")
      if temp > 30:
          print("Mild")
      elif temp > 15:
          print("Hot")
      ```
    ]
    #answer(lines: 1)[3, 6, 5, 4, 1, 2]
  ]
  #part(max: 1, weight: 2)[
    When is the code in the `else` clause executed?
    #answer(lines: 1)[When none of the previous `if`/`elif` conditions is true.]
  ]
  #part(max: 1, weight: 2)[
    How many `elif` clauses can an `if` statement have?
    #answer(lines: 1)[Any number, including none.]
  ]
]

#question("Functions")[
  Consider the following code:
  #listing[
    ```python
    def greet(name, greeting):
        message = greeting + ", " + name + "!"
        return message

    result = greet("Ana", "Hello")
    ```
  ]
  #part(max: 1, weight: 2)[
    What is the name of the function, and what are its parameters?
    #answer(lines: 1)[`greet`; its parameters are `name` and `greeting`.]
  ]
  #part(max: 1, weight: 2)[
    Which line calls the function? What arguments are passed?
    #answer(lines: 1)[Line 5, `result = greet("Ana", "Hello")`; the arguments are `"Ana"` and
    `"Hello"`.]
  ]
  #part(max: 1, weight: 2)[
    What is the value of `result`?
    #answer(lines: 1)[`"Hello, Ana!"`]
  ]
  #part(max: 1, weight: 2)[
    What would `greet("Hello", "Ana")` return? Why is it different?
    #answer(lines: 1)[`"Ana, Hello!"`: arguments are assigned to parameters by position, so now
    `name` is `"Hello"` and `greeting` is `"Ana"`.]
  ]
  #part(max: 1, weight: 2)[
    What does the `return` statement do?
    #answer(lines: 1)[It ends the function and sends a value back to the caller.]
  ]
]

= Problems

#question("Fix the code", max: 5, weight: 15)[
  The following program should ask for the user's name and age, and welcome them only if they are
  at least 18. It contains 5 errors. Find them and write the corrected program.
  #listing[
    ```python
    name = input("What is your name? ")
    age = input("How old are you? ")
    if age => 18
        print("Welcome, " + Name)
    else:
    print("Sorry, you are too young.")
    ```
  ]
  #note[Line 2: missing `int()`; line 3: `=>` should be `>=`, and missing `:`; line 4: `Name` should
  be `name`; line 6: missing indentation.]
  #answer(lines: 12)[
    ```python
    name = input("What is your name? ")
    age = int(input("How old are you? "))
    if age >= 18:
        print("Welcome, " + name)
    else:
        print("Sorry, you are too young.")
    ```
  ]
]

// one code answer for both steps: a list, not parts (parts are graded separately)
#question("Money converter", max: 4, weight: 15)[
  #enum(numbering: "a)",
    [Define a function `convert(amount, rate)` that returns `amount` converted into another currency,
     given the exchange `rate`.],
    [Write a program that asks the user for an amount in euros, converts it to dollars using your
     function with a rate of `1.08`, and prints the result. Example: if the user types `50`, the
     program prints `50.0 euros = 54.0 dollars`.])
  #answer(lines: 14)[
    ```python
    def convert(amount, rate):
        return amount * rate

    euros = float(input("Amount in euros: "))
    dollars = convert(euros, 1.08)
    print(euros, "euros =", dollars, "dollars")
    ```
  ]
]

#question("Password check", max: 4, weight: 15)[
  Write a program that asks the user for a username and a password, then prints (check the conditions
  in this order):
  - #raw("Too short", lang: "txt") if the password has fewer than 8 characters;
  - #raw("Must be different from the username", lang: "txt") if the password is the same as the username;
  - #raw("Password accepted", lang: "txt") otherwise.
  #answer(lines: 14)[
    ```python
    username = input("Username: ")
    password = input("Password: ")
    if len(password) < 8:
        print("Too short")
    elif password == username:
        print("Must be different from the username")
    else:
        print("Password accepted")
    ```
  ]
]
