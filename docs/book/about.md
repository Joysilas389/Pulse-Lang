# About this book

This book is about **Pulse**, a programming language for medicine, and **Argon**, the place
where you write Pulse. Pulse checks units, protects patient data and keeps AI suggestions inside
limits you set, all before a program runs.

The book is made from the Pulse documentation in the repository: the guide, the Argon
manual, the use cases and the references. Every Pulse example in it is run automatically
on every change, and its output is printed underneath, so the examples always match the
language. The pictures of Argon are taken from the real Argon while the book is built.

A new copy of this book is made each time Pulse or Argon changes. The newest one is always
at **joysilas389.github.io/Pulse-Lang/pulse-notes.pdf**, and is linked from the README.

**How to read it.** Part I teaches the language from the first line, a chapter at a time.
Part II is about Argon: a tour with pictures, then the full manual. Part III has complete
medical programs written only in Pulse. The appendices are for looking things up: the cheat
sheet, every error, and every command.

Each chapter has numbered sections, and most sections have a program and the exact output
it prints:

```pulse
var dose = 16 kg * 15 mg/kg;
echo "Paracetamol dose: " + dose;
```

```output
Paracetamol dose: 240 mg
```

> Pulse is a research and teaching language. It is not a medical device and has not been
> validated for clinical use. Programs in this book are examples, not clinical advice.

Pulse is open source under the Apache License 2.0.
