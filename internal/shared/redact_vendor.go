package shared

import "github.com/dlclark/regexp2"

// The vendor token shapes below are the anchored-prefix rules of gitleaks, config/gitleaks.toml
// (https://github.com/gitleaks/gitleaks), changed to take the whole of a longer token instead of
// requiring a delimiter after it. gitleaks is distributed under this license:
//
//	MIT License
//
//	Copyright (c) 2019 Zachary Rice
//
//	Permission is hereby granted, free of charge, to any person obtaining a copy
//	of this software and associated documentation files (the "Software"), to deal
//	in the Software without restriction, including without limitation the rights
//	to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
//	copies of the Software, and to permit persons to whom the Software is
//	furnished to do so, subject to the following conditions:
//
//	The above copyright notice and this permission notice shall be included in all
//	copies or substantial portions of the Software.
//
//	THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
//	IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
//	FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
//	AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
//	LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
//	OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
//	SOFTWARE.
var vendorTokens = regexp2.MustCompile(`\b(?:`+
	`(?:sk|rk)_(?:test|live|prod)_[a-zA-Z0-9]{10,}`+ // Stripe
	`|AIza[\w-]{35,}`+ // Google
	`|(?i:npm_[a-z0-9]{36,})`+
	`|hf_[a-zA-Z]{34,}`+ // Hugging Face
	`|SG\.(?i:[a-z0-9=_\-.]{66,})`+ // SendGrid
	`)`, regexp2.None)
