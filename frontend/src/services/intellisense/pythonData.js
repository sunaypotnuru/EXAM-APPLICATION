/**
 * Offline Python IntelliSense Data:
 * - Standard Library & Data Science / ML Modules
 * - Module, Sub-module, and Type Member Definitions
 * - Built-in Functions, Exceptions, Keywords & Snippets
 * - Function Signatures for SignatureHelp & Hover
 */

export const PY_MODULES = [
  // Data Science & Machine Learning
  { name: 'sklearn', doc: 'Scikit-Learn: Machine learning & statistical modeling library.' },
  { name: 'sklearn.model_selection', doc: 'Model selection: train_test_split, KFold, cross_val_score, GridSearchCV.' },
  { name: 'sklearn.linear_model', doc: 'Linear models: LinearRegression, LogisticRegression, Ridge, Lasso.' },
  { name: 'sklearn.ensemble', doc: 'Ensemble methods: RandomForestClassifier, GradientBoosting, AdaBoost.' },
  { name: 'sklearn.metrics', doc: 'Evaluation metrics: accuracy_score, confusion_matrix, classification_report, f1_score.' },
  { name: 'sklearn.preprocessing', doc: 'Feature preprocessing: StandardScaler, MinMaxScaler, LabelEncoder, OneHotEncoder.' },
  { name: 'sklearn.tree', doc: 'Decision trees: DecisionTreeClassifier, DecisionTreeRegressor, plot_tree.' },
  { name: 'sklearn.cluster', doc: 'Clustering algorithms: KMeans, DBSCAN, AgglomerativeClustering.' },
  { name: 'sklearn.svm', doc: 'Support Vector Machines: SVC, SVR, LinearSVC.' },
  { name: 'sklearn.neighbors', doc: 'Nearest neighbors: KNeighborsClassifier, KNeighborsRegressor.' },
  { name: 'sklearn.naive_bayes', doc: 'Naive Bayes: GaussianNB, MultinomialNB, BernoulliNB.' },
  { name: 'sklearn.neural_network', doc: 'Neural networks: MLPClassifier, MLPRegressor.' },
  { name: 'sklearn.decomposition', doc: 'Matrix decomposition: PCA, TruncatedSVD, FastICA.' },
  { name: 'sklearn.feature_extraction', doc: 'Feature extraction from text and images.' },
  { name: 'sklearn.feature_extraction.text', doc: 'Text feature extraction: TfidfVectorizer, CountVectorizer.' },
  { name: 'sklearn.feature_selection', doc: 'Feature selection algorithms: SelectKBest, RFE, chi2.' },
  { name: 'sklearn.impute', doc: 'Missing value imputation: SimpleImputer, KNNImputer.' },
  { name: 'sklearn.pipeline', doc: 'Pipeline and feature union tools: Pipeline, make_pipeline.' },
  { name: 'sklearn.datasets', doc: 'Toy and benchmark datasets: load_iris, load_digits, make_classification.' },
  { name: 'numpy', doc: 'NumPy: Fast multidimensional arrays, mathematical and linear algebra operations.' },
  { name: 'pandas', doc: 'Pandas: High-performance data structures (DataFrames, Series) and analytics.' },
  { name: 'matplotlib', doc: 'Matplotlib: Comprehensive 2D plotting library.' },
  { name: 'matplotlib.pyplot', doc: 'Pyplot: State-based interface to matplotlib for interactive plotting.' },
  { name: 'seaborn', doc: 'Seaborn: Statistical data visualization based on matplotlib.' },
  { name: 'scipy', doc: 'SciPy: Scientific algorithms for mathematics, science, and engineering.' },
  { name: 'scipy.stats', doc: 'SciPy Statistics: Probability distributions and statistical tests.' },
  { name: 'scipy.optimize', doc: 'SciPy Optimization: Root finding, curve fitting, and minimization.' },
  { name: 'torch', doc: 'PyTorch: Deep learning platform with GPU tensor computation.' },
  { name: 'torch.nn', doc: 'PyTorch Neural Networks: Linear, Conv2d, Loss functions, Activations.' },
  { name: 'torch.optim', doc: 'PyTorch Optimization algorithms: Adam, SGD, RMSprop.' },
  { name: 'torch.utils.data', doc: 'PyTorch Dataset and DataLoader utilities.' },
  { name: 'tensorflow', doc: 'TensorFlow: End-to-end open source machine learning platform.' },
  { name: 'tensorflow.keras', doc: 'Keras: High-level neural networks API for TensorFlow.' },
  { name: 'cv2', doc: 'OpenCV: Computer vision, image processing, and video analysis.' },
  // Python Standard Library
  { name: 'math', doc: 'Mathematical functions (sqrt, pow, floor, ceil, sin, cos, pi).' },
  { name: 'os', doc: 'Operating system interfaces, environment variables, filesystem operations.' },
  { name: 'os.path', doc: 'Common pathname manipulations (join, exists, isfile, isdir).' },
  { name: 'sys', doc: 'System-specific parameters and functions (argv, stdin, stdout, exit).' },
  { name: 'json', doc: 'JSON encoder and decoder (loads, dumps, load, dump).' },
  { name: 'random', doc: 'Pseudo-random number generation (randint, choice, sample, shuffle).' },
  { name: 're', doc: 'Regular expression operations (match, search, findall, sub, split).' },
  { name: 'datetime', doc: 'Basic date and time types (datetime, date, time, timedelta).' },
  { name: 'collections', doc: 'Specialized container datatypes (deque, Counter, defaultdict, namedtuple).' },
  { name: 'itertools', doc: 'Functions creating iterators for efficient looping (combinations, permutations).' },
  { name: 'functools', doc: 'Higher-order functions and operations on callable objects (lru_cache, reduce, partial).' },
  { name: 'heapq', doc: 'Heap queue algorithm (priority queue implementation).' },
  { name: 'bisect', doc: 'Array bisection algorithm for binary search operations.' },
  { name: 'csv', doc: 'CSV file reading and writing utilities.' },
  { name: 'time', doc: 'Time access and conversions (time, sleep, perf_counter).' },
  { name: 'shutil', doc: 'High-level file and directory operations.' },
  { name: 'pathlib', doc: 'Object-oriented filesystem paths (Path).' },
  { name: 'typing', doc: 'Support for type hints (List, Dict, Tuple, Optional, Any, Callable).' },
  { name: 'copy', doc: 'Shallow and deep copy operations.' },
  { name: 'requests', doc: 'HTTP library for sending REST requests.' },
  { name: 'flask', doc: 'Lightweight WSGI web application framework.' },
  { name: 'sqlite3', doc: 'Embedded relational SQL database engine.' },
  { name: 'threading', doc: 'Thread-based parallelism (Thread, Lock, Event, Semaphore).' },
  { name: 'multiprocessing', doc: 'Process-based parallelism (Process, Pool, Queue).' },
  { name: 'queue', doc: 'Synchronized queue classes (Queue, LifoQueue, PriorityQueue).' },
  { name: 'string', doc: 'Common string operations and constants (ascii_lowercase, digits).' },
  { name: 'statistics', doc: 'Mathematical statistics functions (mean, median, mode, stdev).' },
  { name: 'fractions', doc: 'Rational number arithmetic (Fraction).' },
  { name: 'decimal', doc: 'Decimal fixed-point and floating-point arithmetic (Decimal).' },
  { name: 'hashlib', doc: 'Secure hashes and message digests (sha256, md5).' },
  { name: 'pprint', doc: 'Data pretty printer (pprint, pformat).' },
  { name: 'io', doc: 'Core tools for working with streams (StringIO, BytesIO).' },
  { name: 'logging', doc: 'Logging facility for Python (basicConfig, getLogger, info, error).' },
  { name: 'argparse', doc: 'Parser for command-line options, arguments and sub-commands.' },
  { name: 'unittest', doc: 'Unit testing framework (TestCase, main).' },
  { name: 'urllib', doc: 'URL handling modules.' },
  { name: 'urllib.request', doc: 'Extensible library for opening URLs (urlopen, Request).' }
];

export const PY_MEMBERS = {
  sklearn: [
    { label: 'model_selection', kind: 'Module', doc: 'train_test_split, KFold, cross_val_score, GridSearchCV' },
    { label: 'linear_model', kind: 'Module', doc: 'LinearRegression, LogisticRegression, Ridge, Lasso' },
    { label: 'ensemble', kind: 'Module', doc: 'RandomForestClassifier, GradientBoosting, AdaBoost' },
    { label: 'metrics', kind: 'Module', doc: 'accuracy_score, precision_score, recall_score, f1_score, confusion_matrix' },
    { label: 'preprocessing', kind: 'Module', doc: 'StandardScaler, MinMaxScaler, LabelEncoder, OneHotEncoder' },
    { label: 'tree', kind: 'Module', doc: 'DecisionTreeClassifier, DecisionTreeRegressor, plot_tree' },
    { label: 'cluster', kind: 'Module', doc: 'KMeans, DBSCAN, AgglomerativeClustering' },
    { label: 'svm', kind: 'Module', doc: 'SVC, SVR, LinearSVC' },
    { label: 'neighbors', kind: 'Module', doc: 'KNeighborsClassifier, KNeighborsRegressor' },
    { label: 'naive_bayes', kind: 'Module', doc: 'GaussianNB, MultinomialNB, BernoulliNB' },
    { label: 'neural_network', kind: 'Module', doc: 'MLPClassifier, MLPRegressor' },
    { label: 'decomposition', kind: 'Module', doc: 'PCA, TruncatedSVD, FastICA' },
    { label: 'feature_extraction', kind: 'Module', doc: 'text.TfidfVectorizer, text.CountVectorizer' },
    { label: 'feature_selection', kind: 'Module', doc: 'SelectKBest, RFE, chi2' },
    { label: 'impute', kind: 'Module', doc: 'SimpleImputer, KNNImputer' },
    { label: 'pipeline', kind: 'Module', doc: 'Pipeline, make_pipeline' },
    { label: 'datasets', kind: 'Module', doc: 'load_iris, load_digits, make_classification, make_regression' }
  ],
  'sklearn.model_selection': [
    { label: 'train_test_split', kind: 'Function', signature: 'train_test_split(*arrays, test_size=None, train_size=None, random_state=None, shuffle=True, stratify=None)', doc: 'Split arrays or matrices into random train and test subsets.' },
    { label: 'cross_val_score', kind: 'Function', signature: 'cross_val_score(estimator, X, y=None, scoring=None, cv=None)', doc: 'Evaluate a score by cross-validation.' },
    { label: 'cross_validate', kind: 'Function', signature: 'cross_validate(estimator, X, y=None, scoring=None, cv=None)', doc: 'Evaluate metric(s) by cross-validation and record fit/score times.' },
    { label: 'KFold', kind: 'Class', signature: 'KFold(n_splits=5, *, shuffle=False, random_state=None)', doc: 'K-Folds cross-validator.' },
    { label: 'StratifiedKFold', kind: 'Class', signature: 'StratifiedKFold(n_splits=5, *, shuffle=False, random_state=None)', doc: 'Stratified K-Folds cross-validator preserving class balance.' },
    { label: 'GridSearchCV', kind: 'Class', signature: 'GridSearchCV(estimator, param_grid, *, scoring=None, cv=None)', doc: 'Exhaustive search over specified parameter values for an estimator.' },
    { label: 'RandomizedSearchCV', kind: 'Class', signature: 'RandomizedSearchCV(estimator, param_distributions, *, n_iter=10, cv=None)', doc: 'Randomized search on hyper parameters.' }
  ],
  'sklearn.metrics': [
    { label: 'accuracy_score', kind: 'Function', signature: 'accuracy_score(y_true, y_pred, *, normalize=True)', doc: 'Accuracy classification score.' },
    { label: 'precision_score', kind: 'Function', signature: 'precision_score(y_true, y_pred, *, average="binary")', doc: 'Compute precision: tp / (tp + fp).' },
    { label: 'recall_score', kind: 'Function', signature: 'recall_score(y_true, y_pred, *, average="binary")', doc: 'Compute recall: tp / (tp + fn).' },
    { label: 'f1_score', kind: 'Function', signature: 'f1_score(y_true, y_pred, *, average="binary")', doc: 'Compute the F1 score (balanced F-score).' },
    { label: 'confusion_matrix', kind: 'Function', signature: 'confusion_matrix(y_true, y_pred, *, labels=None)', doc: 'Compute confusion matrix to evaluate classification accuracy.' },
    { label: 'classification_report', kind: 'Function', signature: 'classification_report(y_true, y_pred, *, target_names=None)', doc: 'Build a text report showing the main classification metrics.' },
    { label: 'mean_squared_error', kind: 'Function', signature: 'mean_squared_error(y_true, y_pred)', doc: 'Mean squared error regression loss.' },
    { label: 'mean_absolute_error', kind: 'Function', signature: 'mean_absolute_error(y_true, y_pred)', doc: 'Mean absolute error regression loss.' },
    { label: 'r2_score', kind: 'Function', signature: 'r2_score(y_true, y_pred)', doc: 'R^2 (coefficient of determination) regression score function.' },
    { label: 'roc_auc_score', kind: 'Function', signature: 'roc_auc_score(y_true, y_score)', doc: 'Compute Area Under the ROC Curve.' },
    { label: 'roc_curve', kind: 'Function', signature: 'roc_curve(y_true, y_score)', doc: 'Compute Receiver operating characteristic (ROC) curve.' },
    { label: 'silhouette_score', kind: 'Function', signature: 'silhouette_score(X, labels, *, metric="euclidean")', doc: 'Compute mean Silhouette Coefficient of all samples.' }
  ],
  'sklearn.linear_model': [
    { label: 'LinearRegression', kind: 'Class', doc: 'Ordinary least squares Linear Regression.' },
    { label: 'LogisticRegression', kind: 'Class', doc: 'Logistic Regression classifier.' },
    { label: 'Ridge', kind: 'Class', doc: 'Linear least squares with l2 regularization.' },
    { label: 'Lasso', kind: 'Class', doc: 'Linear Model trained with L1 prior as regularizer.' },
    { label: 'ElasticNet', kind: 'Class', doc: 'Linear regression with combined L1 and L2 priors.' },
    { label: 'SGDClassifier', kind: 'Class', doc: 'Linear classifiers with SGD training.' }
  ],
  'sklearn.ensemble': [
    { label: 'RandomForestClassifier', kind: 'Class', doc: 'Random Forest classifier ensemble.' },
    { label: 'RandomForestRegressor', kind: 'Class', doc: 'Random Forest regressor ensemble.' },
    { label: 'GradientBoostingClassifier', kind: 'Class', doc: 'Gradient Boosting for classification.' },
    { label: 'GradientBoostingRegressor', kind: 'Class', doc: 'Gradient Boosting for regression.' },
    { label: 'AdaBoostClassifier', kind: 'Class', doc: 'An AdaBoost classifier.' },
    { label: 'VotingClassifier', kind: 'Class', doc: 'Soft or hard voting classifier ensemble.' }
  ],
  'sklearn.preprocessing': [
    { label: 'StandardScaler', kind: 'Class', doc: 'Standardize features by removing the mean and scaling to unit variance.' },
    { label: 'MinMaxScaler', kind: 'Class', doc: 'Transform features by scaling each feature to a given range.' },
    { label: 'RobustScaler', kind: 'Class', doc: 'Scale features using statistics that are robust to outliers.' },
    { label: 'LabelEncoder', kind: 'Class', doc: 'Encode target labels with value between 0 and n_classes-1.' },
    { label: 'OneHotEncoder', kind: 'Class', doc: 'Encode categorical features as a one-hot numeric array.' },
    { label: 'OrdinalEncoder', kind: 'Class', doc: 'Encode categorical features as an integer array.' },
    { label: 'PolynomialFeatures', kind: 'Class', doc: 'Generate polynomial and interaction features.' }
  ],
  'sklearn.tree': [
    { label: 'DecisionTreeClassifier', kind: 'Class', doc: 'A decision tree classifier.' },
    { label: 'DecisionTreeRegressor', kind: 'Class', doc: 'A decision tree regressor.' },
    { label: 'plot_tree', kind: 'Function', doc: 'Plot a decision tree diagram.' }
  ],
  'sklearn.cluster': [
    { label: 'KMeans', kind: 'Class', doc: 'K-Means clustering algorithm.' },
    { label: 'DBSCAN', kind: 'Class', doc: 'Density-Based Spatial Clustering of Applications with Noise.' },
    { label: 'AgglomerativeClustering', kind: 'Class', doc: 'Hierarchical agglomerative clustering.' }
  ],
  'sklearn.svm': [
    { label: 'SVC', kind: 'Class', doc: 'C-Support Vector Classification.' },
    { label: 'SVR', kind: 'Class', doc: 'Epsilon-Support Vector Regression.' },
    { label: 'LinearSVC', kind: 'Class', doc: 'Linear Support Vector Classification.' }
  ],
  'sklearn.neighbors': [
    { label: 'KNeighborsClassifier', kind: 'Class', doc: 'Classifier implementing the k-nearest neighbors vote.' },
    { label: 'KNeighborsRegressor', kind: 'Class', doc: 'Regression based on k-nearest neighbors.' }
  ],
  'sklearn.naive_bayes': [
    { label: 'GaussianNB', kind: 'Class', doc: 'Gaussian Naive Bayes classifier for continuous features.' },
    { label: 'MultinomialNB', kind: 'Class', doc: 'Naive Bayes classifier for multinomial models.' },
    { label: 'BernoulliNB', kind: 'Class', doc: 'Naive Bayes classifier for multivariate Bernoulli models.' }
  ],
  'sklearn.neural_network': [
    { label: 'MLPClassifier', kind: 'Class', doc: 'Multi-layer Perceptron classifier.' },
    { label: 'MLPRegressor', kind: 'Class', doc: 'Multi-layer Perceptron regressor.' }
  ],
  'sklearn.decomposition': [
    { label: 'PCA', kind: 'Class', doc: 'Principal Component Analysis (PCA) linear dimensionality reduction.' },
    { label: 'TruncatedSVD', kind: 'Class', doc: 'Dimensionality reduction using truncated SVD.' },
    { label: 'FastICA', kind: 'Class', doc: 'FastICA: a fast algorithm for Independent Component Analysis.' }
  ],
  'sklearn.feature_extraction': [
    { label: 'text', kind: 'Module', doc: 'Text feature extraction module.' }
  ],
  'sklearn.feature_extraction.text': [
    { label: 'TfidfVectorizer', kind: 'Class', doc: 'Convert a collection of raw documents to a matrix of TF-IDF features.' },
    { label: 'CountVectorizer', kind: 'Class', doc: 'Convert a collection of text documents to a matrix of token counts.' }
  ],
  'sklearn.feature_selection': [
    { label: 'SelectKBest', kind: 'Class', doc: 'Select features according to the k highest scores.' },
    { label: 'RFE', kind: 'Class', doc: 'Feature ranking with recursive feature elimination.' },
    { label: 'chi2', kind: 'Function', doc: 'Compute chi-squared stats between each non-negative feature and class.' }
  ],
  'sklearn.impute': [
    { label: 'SimpleImputer', kind: 'Class', doc: 'Univariate imputer for completing missing values.' },
    { label: 'KNNImputer', kind: 'Class', doc: 'Imputation for completing missing values using k-Nearest Neighbors.' }
  ],
  'sklearn.pipeline': [
    { label: 'Pipeline', kind: 'Class', doc: 'Pipeline of transforms with a final estimator.' },
    { label: 'make_pipeline', kind: 'Function', doc: 'Construct a Pipeline from the given transformers and estimators.' }
  ],
  'sklearn.datasets': [
    { label: 'load_iris', kind: 'Function', doc: 'Load and return the iris dataset (classification).' },
    { label: 'load_digits', kind: 'Function', doc: 'Load and return the digits dataset (classification).' },
    { label: 'load_breast_cancer', kind: 'Function', doc: 'Load and return the breast cancer dataset.' },
    { label: 'load_diabetes', kind: 'Function', doc: 'Load and return the diabetes dataset (regression).' },
    { label: 'make_classification', kind: 'Function', doc: 'Generate a random n-class classification problem.' },
    { label: 'make_regression', kind: 'Function', doc: 'Generate a random regression problem.' },
    { label: 'make_blobs', kind: 'Function', doc: 'Generate isotropic Gaussian blobs for clustering.' }
  ],
  estimator: [
    { label: 'fit', kind: 'Method', signature: 'fit(X, y=None)', doc: 'Fit the model according to the given training data.' },
    { label: 'predict', kind: 'Method', signature: 'predict(X)', doc: 'Predict class labels or target values for samples in X.' },
    { label: 'predict_proba', kind: 'Method', signature: 'predict_proba(X)', doc: 'Probability estimates for classification.' },
    { label: 'score', kind: 'Method', signature: 'score(X, y)', doc: 'Return the mean accuracy or R^2 score.' },
    { label: 'transform', kind: 'Method', signature: 'transform(X)', doc: 'Transform X according to fitted model or scaler.' },
    { label: 'fit_transform', kind: 'Method', signature: 'fit_transform(X, y=None)', doc: 'Fit to data, then transform it.' },
    { label: 'fit_predict', kind: 'Method', signature: 'fit_predict(X, y=None)', doc: 'Fit and return cluster labels or predictions.' },
    { label: 'decision_function', kind: 'Method', doc: 'Evaluate the decision function for the samples in X.' },
    { label: 'get_params', kind: 'Method', doc: 'Get parameters for this estimator.' },
    { label: 'set_params', kind: 'Method', doc: 'Set the parameters of this estimator.' },
    { label: 'feature_importances_', kind: 'Property', doc: 'The impurity-based feature importances.' },
    { label: 'coef_', kind: 'Property', doc: 'Estimated coefficients for the linear model.' },
    { label: 'intercept_', kind: 'Property', doc: 'Independent term in mathematical model.' }
  ],
  numpy: [
    { label: 'array', kind: 'Function', signature: 'array(object, dtype=None, copy=True, order="K", ndmin=0)', doc: 'Create a NumPy ndarray.' },
    { label: 'zeros', kind: 'Function', signature: 'zeros(shape, dtype=float)', doc: 'Return a new array of given shape and type, filled with zeros.' },
    { label: 'ones', kind: 'Function', signature: 'ones(shape, dtype=float)', doc: 'Return a new array of given shape and type, filled with ones.' },
    { label: 'full', kind: 'Function', signature: 'full(shape, fill_value, dtype=None)', doc: 'Return a new array filled with fill_value.' },
    { label: 'empty', kind: 'Function', signature: 'empty(shape, dtype=float)', doc: 'Return a new uninitialized array of given shape.' },
    { label: 'eye', kind: 'Function', signature: 'eye(N, M=None, k=0, dtype=float)', doc: 'Return a 2-D array with ones on the diagonal and zeros elsewhere.' },
    { label: 'arange', kind: 'Function', signature: 'arange([start] stop[, step], dtype=None)', doc: 'Return evenly spaced values within a given interval.' },
    { label: 'linspace', kind: 'Function', signature: 'linspace(start, stop, num=50, endpoint=True)', doc: 'Return evenly spaced numbers over a specified interval.' },
    { label: 'reshape', kind: 'Function', signature: 'reshape(a, newshape)', doc: 'Gives a new shape to an array without changing its data.' },
    { label: 'dot', kind: 'Function', signature: 'dot(a, b)', doc: 'Dot product of two arrays.' },
    { label: 'matmul', kind: 'Function', signature: 'matmul(x1, x2)', doc: 'Matrix product of two arrays.' },
    { label: 'mean', kind: 'Function', signature: 'mean(a, axis=None, dtype=None)', doc: 'Compute the arithmetic mean along the specified axis.' },
    { label: 'median', kind: 'Function', signature: 'median(a, axis=None)', doc: 'Compute the median along the specified axis.' },
    { label: 'std', kind: 'Function', signature: 'std(a, axis=None)', doc: 'Compute the standard deviation along the specified axis.' },
    { label: 'var', kind: 'Function', signature: 'var(a, axis=None)', doc: 'Compute the variance along the specified axis.' },
    { label: 'sum', kind: 'Function', signature: 'sum(a, axis=None)', doc: 'Sum of array elements over a given axis.' },
    { label: 'min', kind: 'Function', doc: 'Return the minimum of an array or minimum along an axis.' },
    { label: 'max', kind: 'Function', doc: 'Return the maximum of an array or maximum along an axis.' },
    { label: 'argmin', kind: 'Function', doc: 'Returns the indices of the minimum values along an axis.' },
    { label: 'argmax', kind: 'Function', doc: 'Returns the indices of the maximum values along an axis.' },
    { label: 'where', kind: 'Function', signature: 'where(condition, [x, y])', doc: 'Return elements chosen from x or y depending on condition.' },
    { label: 'unique', kind: 'Function', doc: 'Find the unique elements of an array.' },
    { label: 'sort', kind: 'Function', doc: 'Return a sorted copy of an array.' },
    { label: 'argsort', kind: 'Function', doc: 'Returns the indices that would sort an array.' },
    { label: 'concatenate', kind: 'Function', doc: 'Join a sequence of arrays along an existing axis.' },
    { label: 'stack', kind: 'Function', doc: 'Join a sequence of arrays along a new axis.' },
    { label: 'vstack', kind: 'Function', doc: 'Stack arrays in sequence vertically (row wise).' },
    { label: 'hstack', kind: 'Function', doc: 'Stack arrays in sequence horizontally (column wise).' },
    { label: 'sqrt', kind: 'Function', doc: 'Return the non-negative square-root of an array, element-wise.' },
    { label: 'exp', kind: 'Function', doc: 'Calculate the exponential of all elements.' },
    { label: 'log', kind: 'Function', doc: 'Natural logarithm, element-wise.' },
    { label: 'clip', kind: 'Function', doc: 'Clip (limit) the values in an array.' },
    { label: 'random', kind: 'Module', doc: 'NumPy random sampling submodule.' },
    { label: 'linalg', kind: 'Module', doc: 'NumPy linear algebra submodule.' },
    { label: 'pi', kind: 'Constant', doc: 'Mathematical constant pi.' },
    { label: 'inf', kind: 'Constant', doc: 'IEEE 754 floating point representation of positive infinity.' },
    { label: 'nan', kind: 'Constant', doc: 'IEEE 754 floating point representation of Not a Number.' }
  ],
  'numpy.random': [
    { label: 'seed', kind: 'Function', doc: 'Seed the legacy RandomState generator.' },
    { label: 'rand', kind: 'Function', doc: 'Random values in a given shape from uniform [0, 1).' },
    { label: 'randn', kind: 'Function', doc: 'Samples from standard normal distribution.' },
    { label: 'randint', kind: 'Function', doc: 'Return random integers from low (inclusive) to high (exclusive).' },
    { label: 'choice', kind: 'Function', doc: 'Generate a random sample from a given 1-D array.' },
    { label: 'shuffle', kind: 'Function', doc: 'Modify a sequence in-place by shuffling its contents.' },
    { label: 'normal', kind: 'Function', doc: 'Draw random samples from a normal (Gaussian) distribution.' },
    { label: 'uniform', kind: 'Function', doc: 'Draw samples from a uniform distribution.' },
    { label: 'default_rng', kind: 'Function', doc: 'Construct a new Generator with default BitGenerator (PCG64).' }
  ],
  'numpy.linalg': [
    { label: 'inv', kind: 'Function', doc: 'Compute the (multiplicative) inverse of a matrix.' },
    { label: 'det', kind: 'Function', doc: 'Compute the determinant of an array.' },
    { label: 'norm', kind: 'Function', doc: 'Matrix or vector norm.' },
    { label: 'eig', kind: 'Function', doc: 'Compute eigenvalues and right eigenvectors of a square array.' },
    { label: 'svd', kind: 'Function', doc: 'Singular Value Decomposition.' },
    { label: 'solve', kind: 'Function', doc: 'Solve a linear matrix equation ax = b.' }
  ],
  ndarray: [
    { label: 'shape', kind: 'Property', doc: 'Tuple of array dimensions.' },
    { label: 'ndim', kind: 'Property', doc: 'Number of array dimensions.' },
    { label: 'size', kind: 'Property', doc: 'Number of elements in the array.' },
    { label: 'dtype', kind: 'Property', doc: 'Data-type of the array elements.' },
    { label: 'T', kind: 'Property', doc: 'View of the transposed array.' },
    { label: 'reshape', kind: 'Method', doc: 'Returns an array containing the same data with a new shape.' },
    { label: 'flatten', kind: 'Method', doc: 'Return a copy of the array collapsed into one dimension.' },
    { label: 'ravel', kind: 'Method', doc: 'Return a flattened array.' },
    { label: 'transpose', kind: 'Method', doc: 'Returns a view of the array with axes transposed.' },
    { label: 'astype', kind: 'Method', doc: 'Copy of the array, cast to a specified type.' },
    { label: 'copy', kind: 'Method', doc: 'Return a copy of the array.' },
    { label: 'sum', kind: 'Method', doc: 'Return the sum of the array elements along the given axis.' },
    { label: 'mean', kind: 'Method', doc: 'Returns the average of the array elements along given axis.' },
    { label: 'std', kind: 'Method', doc: 'Returns the standard deviation of the array elements.' },
    { label: 'min', kind: 'Method', doc: 'Return the minimum along a given axis.' },
    { label: 'max', kind: 'Method', doc: 'Return the maximum along a given axis.' },
    { label: 'argmin', kind: 'Method', doc: 'Return indices of the minimum values along the given axis.' },
    { label: 'argmax', kind: 'Method', doc: 'Return indices of the maximum values along the given axis.' },
    { label: 'dot', kind: 'Method', doc: 'Dot product of two arrays.' },
    { label: 'tolist', kind: 'Method', doc: 'Return the array as a nested Python list.' },
    { label: 'squeeze', kind: 'Method', doc: 'Remove axes of length one from array.' },
    { label: 'sort', kind: 'Method', doc: 'Sort an array in-place.' },
    { label: 'argsort', kind: 'Method', doc: 'Returns the indices that would sort this array.' },
    { label: 'clip', kind: 'Method', doc: 'Return an array whose values are limited to [min, max].' }
  ],
  pandas: [
    { label: 'DataFrame', kind: 'Class', signature: 'DataFrame(data=None, index=None, columns=None, dtype=None)', doc: 'Two-dimensional, size-mutable, tabular data structure.' },
    { label: 'Series', kind: 'Class', signature: 'Series(data=None, index=None, dtype=None, name=None)', doc: 'One-dimensional ndarray with axis labels.' },
    { label: 'read_csv', kind: 'Function', signature: 'read_csv(filepath_or_buffer, sep=",", header="infer", names=None)', doc: 'Read a comma-separated values (csv) file into DataFrame.' },
    { label: 'read_excel', kind: 'Function', signature: 'read_excel(io, sheet_name=0)', doc: 'Read an Excel file into a pandas DataFrame.' },
    { label: 'read_json', kind: 'Function', doc: 'Convert a JSON string to pandas object.' },
    { label: 'concat', kind: 'Function', signature: 'concat(objs, *, axis=0, ignore_index=False)', doc: 'Concatenate pandas objects along a particular axis.' },
    { label: 'merge', kind: 'Function', signature: 'merge(left, right, how="inner", on=None)', doc: 'Merge DataFrame or named Series objects with a database-style join.' },
    { label: 'to_datetime', kind: 'Function', doc: 'Convert argument to datetime.' },
    { label: 'to_numeric', kind: 'Function', doc: 'Convert argument to a numeric type.' },
    { label: 'date_range', kind: 'Function', doc: 'Return a fixed frequency DatetimeIndex.' },
    { label: 'isna', kind: 'Function', doc: 'Detect missing values for an array-like object.' },
    { label: 'notna', kind: 'Function', doc: 'Detect non-missing values for an array-like object.' },
    { label: 'get_dummies', kind: 'Function', doc: 'Convert categorical variable into dummy/indicator variables.' },
    { label: 'pivot_table', kind: 'Function', doc: 'Create a spreadsheet-style pivot table as a DataFrame.' }
  ],
  DataFrame: [
    { label: 'head', kind: 'Method', doc: 'Return the first n rows.' },
    { label: 'tail', kind: 'Method', doc: 'Return the last n rows.' },
    { label: 'describe', kind: 'Method', doc: 'Generate descriptive statistics.' },
    { label: 'info', kind: 'Method', doc: 'Print a concise summary of a DataFrame.' },
    { label: 'shape', kind: 'Property', doc: 'Return a tuple representing the dimensionality of the DataFrame.' },
    { label: 'columns', kind: 'Property', doc: 'The column labels of the DataFrame.' },
    { label: 'index', kind: 'Property', doc: 'The index (row labels) of the DataFrame.' },
    { label: 'dtypes', kind: 'Property', doc: 'Return the dtypes in the DataFrame.' },
    { label: 'values', kind: 'Property', doc: 'Return a Numpy representation of the DataFrame.' },
    { label: 'iloc', kind: 'Property', doc: 'Integer-location based indexing for selection by position.' },
    { label: 'loc', kind: 'Property', doc: 'Access a group of rows and columns by label(s) or boolean array.' },
    { label: 'drop', kind: 'Method', doc: 'Drop specified labels from rows or columns.' },
    { label: 'dropna', kind: 'Method', doc: 'Remove missing values.' },
    { label: 'fillna', kind: 'Method', doc: 'Fill NA/NaN values using the specified method.' },
    { label: 'isna', kind: 'Method', doc: 'Detect missing values.' },
    { label: 'isnull', kind: 'Method', doc: 'Detect missing values (alias of isna).' },
    { label: 'notna', kind: 'Method', doc: 'Detect existing (non-missing) values.' },
    { label: 'duplicated', kind: 'Method', doc: 'Return boolean Series denoting duplicate rows.' },
    { label: 'drop_duplicates', kind: 'Method', doc: 'Return DataFrame with duplicate rows removed.' },
    { label: 'groupby', kind: 'Method', doc: 'Group DataFrame using a mapper or by columns.' },
    { label: 'merge', kind: 'Method', doc: 'Merge DataFrame with another DataFrame.' },
    { label: 'join', kind: 'Method', doc: 'Join columns of another DataFrame.' },
    { label: 'rename', kind: 'Method', doc: 'Rename columns or index labels.' },
    { label: 'astype', kind: 'Method', doc: 'Cast a pandas object to a specified dtype.' },
    { label: 'sort_values', kind: 'Method', doc: 'Sort by the values along either axis.' },
    { label: 'reset_index', kind: 'Method', doc: 'Reset the index of the DataFrame.' },
    { label: 'set_index', kind: 'Method', doc: 'Set the DataFrame index using existing columns.' },
    { label: 'apply', kind: 'Method', doc: 'Apply a function along an axis of the DataFrame.' },
    { label: 'value_counts', kind: 'Method', doc: 'Return a Series containing counts of unique rows.' },
    { label: 'corr', kind: 'Method', doc: 'Compute pairwise correlation of columns.' },
    { label: 'to_numpy', kind: 'Method', doc: 'Convert the DataFrame to a NumPy array.' },
    { label: 'to_dict', kind: 'Method', doc: 'Convert the DataFrame to a dictionary.' },
    { label: 'to_csv', kind: 'Method', doc: 'Write object to a comma-separated values (csv) file.' },
    { label: 'iterrows', kind: 'Method', doc: 'Iterate over DataFrame rows as (index, Series) pairs.' },
    { label: 'copy', kind: 'Method', doc: 'Make a copy of this object indices and data.' }
  ],
  Series: [
    { label: 'head', kind: 'Method', doc: 'Return the first n rows.' },
    { label: 'tail', kind: 'Method', doc: 'Return the last n rows.' },
    { label: 'value_counts', kind: 'Method', doc: 'Return a Series containing counts of unique values.' },
    { label: 'unique', kind: 'Method', doc: 'Return unique values of Series object.' },
    { label: 'nunique', kind: 'Method', doc: 'Return number of unique elements in the object.' },
    { label: 'map', kind: 'Method', doc: 'Map values of Series according to an input mapping or function.' },
    { label: 'apply', kind: 'Method', doc: 'Invoke function on values of Series.' },
    { label: 'fillna', kind: 'Method', doc: 'Fill NA/NaN values.' },
    { label: 'dropna', kind: 'Method', doc: 'Return a new Series with missing values removed.' },
    { label: 'astype', kind: 'Method', doc: 'Cast Series to a specified dtype.' },
    { label: 'sort_values', kind: 'Method', doc: 'Sort by the values.' },
    { label: 'mean', kind: 'Method', doc: 'Return the mean of the values.' },
    { label: 'median', kind: 'Method', doc: 'Return the median of the values.' },
    { label: 'sum', kind: 'Method', doc: 'Return the sum of the values.' },
    { label: 'min', kind: 'Method', doc: 'Return the minimum of the values.' },
    { label: 'max', kind: 'Method', doc: 'Return the maximum of the values.' },
    { label: 'std', kind: 'Method', doc: 'Return sample standard deviation.' },
    { label: 'isin', kind: 'Method', doc: 'Whether elements in Series are contained in values.' },
    { label: 'between', kind: 'Method', doc: 'Return boolean Series equivalent to left <= series <= right.' },
    { label: 'to_list', kind: 'Method', doc: 'Return a list of the values.' },
    { label: 'to_numpy', kind: 'Method', doc: 'A NumPy ndarray representing the values in this Series.' },
    { label: 'str', kind: 'Property', doc: 'Vectorized string functions for Series.' },
    { label: 'dt', kind: 'Property', doc: 'Accessor object for datetimelike properties of the Series values.' }
  ],
  'matplotlib.pyplot': [
    { label: 'plot', kind: 'Function', signature: 'plot(*args, scalex=True, scaley=True, data=None, **kwargs)', doc: 'Plot y versus x as lines and/or markers.' },
    { label: 'scatter', kind: 'Function', signature: 'scatter(x, y, s=None, c=None, marker=None, cmap=None)', doc: 'A scatter plot of y vs. x.' },
    { label: 'bar', kind: 'Function', signature: 'bar(x, height, width=0.8, bottom=None, *, align=\'center\')', doc: 'Make a bar plot.' },
    { label: 'barh', kind: 'Function', signature: 'barh(y, width, height=0.8, left=None, *, align=\'center\')', doc: 'Make a horizontal bar plot.' },
    { label: 'hist', kind: 'Function', signature: 'hist(x, bins=None, range=None, density=False)', doc: 'Compute and plot a histogram.' },
    { label: 'boxplot', kind: 'Function', signature: 'boxplot(x, notch=None, sym=None, vert=None)', doc: 'Make a box and whisker plot.' },
    { label: 'pie', kind: 'Function', signature: 'pie(x, explode=None, labels=None, autopct=None)', doc: 'Plot a pie chart.' },
    { label: 'errorbar', kind: 'Function', signature: 'errorbar(x, y, yerr=None, xerr=None, fmt=\'\')', doc: 'Plot y versus x as lines and/or markers with attached errorbars.' },
    { label: 'imshow', kind: 'Function', signature: 'imshow(X, cmap=None, norm=None, aspect=None)', doc: 'Display data as an image, i.e., on a 2D regular raster.' },
    { label: 'contour', kind: 'Function', signature: 'contour(*args, data=None, **kwargs)', doc: 'Plot contour lines.' },
    { label: 'colorbar', kind: 'Function', signature: 'colorbar(mappable=None, cax=None, ax=None)', doc: 'Add a colorbar to a plot.' },
    { label: 'show', kind: 'Function', doc: 'Display all open figures.' },
    { label: 'title', kind: 'Function', signature: 'title(label, fontdict=None, loc=None, pad=None)', doc: 'Set a title for the Axes.' },
    { label: 'xlabel', kind: 'Function', signature: 'xlabel(xlabel, fontdict=None, labelpad=None)', doc: 'Set the label for the x-axis.' },
    { label: 'ylabel', kind: 'Function', signature: 'ylabel(ylabel, fontdict=None, labelpad=None)', doc: 'Set the label for the y-axis.' },
    { label: 'xticks', kind: 'Function', signature: 'xticks(ticks=None, labels=None)', doc: 'Get or set the current tick locations and labels of the x-axis.' },
    { label: 'yticks', kind: 'Function', signature: 'yticks(ticks=None, labels=None)', doc: 'Get or set the current tick locations and labels of the y-axis.' },
    { label: 'xlim', kind: 'Function', signature: 'xlim(*args, **kwargs)', doc: 'Get or set the x limits of the current axes.' },
    { label: 'ylim', kind: 'Function', signature: 'ylim(*args, **kwargs)', doc: 'Get or set the y limits of the current axes.' },
    { label: 'axis', kind: 'Function', doc: 'Convenience method to get or set axis properties.' },
    { label: 'legend', kind: 'Function', signature: 'legend(*args, **kwargs)', doc: 'Place a legend on the Axes.' },
    { label: 'grid', kind: 'Function', signature: 'grid(visible=None, which=\'major\', axis=\'both\')', doc: 'Configure the grid lines.' },
    { label: 'axhline', kind: 'Function', signature: 'axhline(y=0, xmin=0, xmax=1)', doc: 'Add a horizontal line across the Axes.' },
    { label: 'axvline', kind: 'Function', signature: 'axvline(x=0, ymin=0, ymax=1)', doc: 'Add a vertical line across the Axes.' },
    { label: 'figure', kind: 'Function', signature: 'figure(num=None, figsize=None, dpi=None, facecolor=None)', doc: 'Create a new figure or activate an existing figure.' },
    { label: 'subplot', kind: 'Function', signature: 'subplot(*args, **kwargs)', doc: 'Add an Axes to the current figure.' },
    { label: 'subplots', kind: 'Function', signature: 'subplots(nrows=1, ncols=1, *, sharex=False, sharey=False)', doc: 'Create a figure and a set of subplots.' },
    { label: 'gca', kind: 'Function', doc: 'Get the current Axes.' },
    { label: 'gcf', kind: 'Function', doc: 'Get the current Figure.' },
    { label: 'tight_layout', kind: 'Function', doc: 'Adjust padding between and around subplots.' },
    { label: 'savefig', kind: 'Function', signature: 'savefig(fname, *, dpi=\'figure\', bbox_inches=None)', doc: 'Save the current figure.' },
    { label: 'clf', kind: 'Function', doc: 'Clear the current figure.' },
    { label: 'close', kind: 'Function', doc: 'Close a figure window.' }
  ],
  Axes: [
    { label: 'plot', kind: 'Method', doc: 'Plot y versus x as lines and/or markers.' },
    { label: 'scatter', kind: 'Method', doc: 'A scatter plot of y vs. x.' },
    { label: 'bar', kind: 'Method', doc: 'Make a bar plot.' },
    { label: 'hist', kind: 'Method', doc: 'Plot a histogram.' },
    { label: 'boxplot', kind: 'Method', doc: 'Draw a box and whisker plot.' },
    { label: 'imshow', kind: 'Method', doc: 'Display data as an image.' },
    { label: 'set_title', kind: 'Method', doc: 'Set a title for the Axes.' },
    { label: 'set_xlabel', kind: 'Method', doc: 'Set the label for the x-axis.' },
    { label: 'set_ylabel', kind: 'Method', doc: 'Set the label for the y-axis.' },
    { label: 'set_xlim', kind: 'Method', doc: 'Set the x-axis view limits.' },
    { label: 'set_ylim', kind: 'Method', doc: 'Set the y-axis view limits.' },
    { label: 'legend', kind: 'Method', doc: 'Place a legend on the Axes.' },
    { label: 'grid', kind: 'Method', doc: 'Configure the grid lines.' },
    { label: 'tick_params', kind: 'Method', doc: 'Change the appearance of ticks, tick labels, and gridlines.' },
    { label: 'annotate', kind: 'Method', doc: 'Annotate the point xy with text.' },
    { label: 'axhline', kind: 'Method', doc: 'Add a horizontal line across the Axes.' },
    { label: 'axvline', kind: 'Method', doc: 'Add a vertical line across the Axes.' }
  ],
  Figure: [
    { label: 'add_subplot', kind: 'Method', doc: 'Add an Axes to the figure as part of a subplot arrangement.' },
    { label: 'suptitle', kind: 'Method', doc: 'Add a centered super title to the figure.' },
    { label: 'tight_layout', kind: 'Method', doc: 'Adjust the padding between and around subplots.' },
    { label: 'savefig', kind: 'Method', doc: 'Save the current figure.' },
    { label: 'colorbar', kind: 'Method', doc: 'Add a colorbar to a plot.' },
    { label: 'show', kind: 'Method', doc: 'Display the figure.' }
  ],
  seaborn: [
    { label: 'heatmap', kind: 'Function', signature: 'heatmap(data, *, vmin=None, vmax=None, cmap=None, annot=None)', doc: 'Plot rectangular data as a color-encoded matrix.' },
    { label: 'scatterplot', kind: 'Function', signature: 'scatterplot(data=None, *, x=None, y=None, hue=None, size=None)', doc: 'Draw a scatter plot with semantic groupings.' },
    { label: 'lineplot', kind: 'Function', signature: 'lineplot(data=None, *, x=None, y=None, hue=None)', doc: 'Draw a line plot with semantic groupings.' },
    { label: 'barplot', kind: 'Function', signature: 'barplot(data=None, *, x=None, y=None, hue=None)', doc: 'Show point estimates and errors as rectangular bars.' },
    { label: 'histplot', kind: 'Function', signature: 'histplot(data=None, *, x=None, y=None, hue=None, bins=None, kde=False)', doc: 'Plot univariate or bivariate histograms.' },
    { label: 'kdeplot', kind: 'Function', signature: 'kdeplot(data=None, *, x=None, y=None, hue=None)', doc: 'Plot univariate or bivariate kernel density distributions.' },
    { label: 'boxplot', kind: 'Function', signature: 'boxplot(data=None, *, x=None, y=None, hue=None)', doc: 'Draw a box plot.' },
    { label: 'violinplot', kind: 'Function', signature: 'violinplot(data=None, *, x=None, y=None, hue=None)', doc: 'Draw a combination of boxplot and kernel density estimate.' },
    { label: 'pairplot', kind: 'Function', signature: 'pairplot(data, *, hue=None, vars=None)', doc: 'Plot pairwise relationships in a dataset.' },
    { label: 'regplot', kind: 'Function', signature: 'regplot(data=None, *, x=None, y=None)', doc: 'Plot data and a linear regression model fit.' },
    { label: 'jointplot', kind: 'Function', signature: 'jointplot(data=None, *, x=None, y=None, hue=None)', doc: 'Draw a plot of two variables with bivariate and univariate graphs.' },
    { label: 'countplot', kind: 'Function', signature: 'countplot(data=None, *, x=None, y=None, hue=None)', doc: 'Show counts of observations in each categorical bin.' },
    { label: 'set_theme', kind: 'Function', signature: 'set_theme(context=\'notebook\', style=\'darkgrid\', palette=\'deep\')', doc: 'Set the aspect of the visual theme.' }
  ],
  'scipy.stats': [
    { label: 'ttest_ind', kind: 'Function', doc: 'Calculate the T-test for the means of two independent samples.' },
    { label: 'ttest_rel', kind: 'Function', doc: 'Calculate the T-test on TWO RELATED samples.' },
    { label: 'pearsonr', kind: 'Function', doc: 'Pearson correlation coefficient and p-value.' },
    { label: 'spearmanr', kind: 'Function', doc: 'Calculate a Spearman correlation coefficient.' },
    { label: 'chi2_contingency', kind: 'Function', doc: 'Chi-square test of independence of variables.' },
    { label: 'norm', kind: 'Class', doc: 'A normal continuous random variable.' },
    { label: 'shapiro', kind: 'Function', doc: 'Perform the Shapiro-Wilk test for normality.' },
    { label: 'zscore', kind: 'Function', doc: 'Compute the z score of each value in the sample.' }
  ],
  'scipy.optimize': [
    { label: 'minimize', kind: 'Function', doc: 'Minimization of scalar function of one or more variables.' },
    { label: 'curve_fit', kind: 'Function', doc: 'Use non-linear least squares to fit a function f to data.' },
    { label: 'root', kind: 'Function', doc: 'Find a root of a vector function.' },
    { label: 'linprog', kind: 'Function', doc: 'Linear programming minimization.' }
  ],
  torch: [
    { label: 'tensor', kind: 'Function', doc: 'Constructs a tensor with data.' },
    { label: 'zeros', kind: 'Function', doc: 'Returns a tensor filled with scalar value 0.' },
    { label: 'ones', kind: 'Function', doc: 'Returns a tensor filled with scalar value 1.' },
    { label: 'randn', kind: 'Function', doc: 'Returns a tensor filled with random numbers from standard normal.' },
    { label: 'rand', kind: 'Function', doc: 'Returns a tensor filled with random numbers on [0, 1).' },
    { label: 'arange', kind: 'Function', doc: 'Returns a 1-D tensor with values from start to end.' },
    { label: 'matmul', kind: 'Function', doc: 'Matrix product of two tensors.' },
    { label: 'cat', kind: 'Function', doc: 'Concatenates the given sequence of tensors.' },
    { label: 'stack', kind: 'Function', doc: 'Concatenates a sequence of tensors along a new dimension.' },
    { label: 'no_grad', kind: 'Class', doc: 'Context-manager that disabled gradient calculation.' },
    { label: 'save', kind: 'Function', doc: 'Saves an object to a disk file.' },
    { label: 'load', kind: 'Function', doc: 'Loads an object saved with torch.save() from a file.' },
    { label: 'nn', kind: 'Module', doc: 'Neural network layers, losses, and containers.' },
    { label: 'optim', kind: 'Module', doc: 'Optimization algorithms (Adam, SGD, etc.).' },
    { label: 'cuda', kind: 'Module', doc: 'CUDA utilities.' },
    { label: 'utils', kind: 'Module', doc: 'PyTorch utilities including data.DataLoader.' },
    { label: 'device', kind: 'Class', doc: 'Device representation for tensor allocations.' }
  ],
  'torch.cuda': [
    { label: 'is_available', kind: 'Function', doc: 'Returns a bool indicating if CUDA is currently available.' },
    { label: 'device_count', kind: 'Function', doc: 'Returns the number of GPUs available.' }
  ],
  'torch.nn': [
    { label: 'Module', kind: 'Class', doc: 'Base class for all neural network modules.' },
    { label: 'Linear', kind: 'Class', doc: 'Applies a linear transformation: y = xA^T + b.' },
    { label: 'Conv2d', kind: 'Class', doc: 'Applies a 2D convolution over an input signal.' },
    { label: 'MaxPool2d', kind: 'Class', doc: 'Applies a 2D max pooling over an input signal.' },
    { label: 'BatchNorm1d', kind: 'Class', doc: 'Applies Batch Normalization over a 2D or 3D input.' },
    { label: 'BatchNorm2d', kind: 'Class', doc: 'Applies Batch Normalization over a 4D input.' },
    { label: 'LSTM', kind: 'Class', doc: 'Applies a multi-layer long short-term memory (LSTM) RNN.' },
    { label: 'Embedding', kind: 'Class', doc: 'A simple lookup table that stores embeddings.' },
    { label: 'ReLU', kind: 'Class', doc: 'Applies the rectified linear unit function element-wise.' },
    { label: 'GELU', kind: 'Class', doc: 'Applies the Gaussian Error Linear Units function.' },
    { label: 'Sigmoid', kind: 'Class', doc: 'Applies Sigmoid(x) = 1 / (1 + exp(-x)).' },
    { label: 'Tanh', kind: 'Class', doc: 'Applies the Hyperbolic Tangent (Tanh) function.' },
    { label: 'Softmax', kind: 'Class', doc: 'Applies Softmax function to an n-dimensional input Tensor.' },
    { label: 'CrossEntropyLoss', kind: 'Class', doc: 'Computes cross entropy loss between input logits and target.' },
    { label: 'BCELoss', kind: 'Class', doc: 'Binary Cross Entropy between target and input probabilities.' },
    { label: 'MSELoss', kind: 'Class', doc: 'Measures the mean squared error.' },
    { label: 'Sequential', kind: 'Class', doc: 'A sequential container of modules.' },
    { label: 'Dropout', kind: 'Class', doc: 'Randomly zeroes elements with probability p.' },
    { label: 'Flatten', kind: 'Class', doc: 'Flattens a contiguous range of dims into a tensor.' }
  ],
  'torch.optim': [
    { label: 'Adam', kind: 'Class', doc: 'Implements Adam algorithm.' },
    { label: 'AdamW', kind: 'Class', doc: 'Implements AdamW algorithm.' },
    { label: 'SGD', kind: 'Class', doc: 'Implements stochastic gradient descent.' },
    { label: 'RMSprop', kind: 'Class', doc: 'Implements RMSprop algorithm.' }
  ],
  'torch.utils.data': [
    { label: 'Dataset', kind: 'Class', doc: 'An abstract class representing a Dataset.' },
    { label: 'TensorDataset', kind: 'Class', doc: 'Dataset wrapping tensors.' },
    { label: 'DataLoader', kind: 'Class', doc: 'Combines a dataset and a sampler, and provides an iterable.' }
  ],
  Tensor: [
    { label: 'shape', kind: 'Property', doc: 'Returns the size of the self tensor.' },
    { label: 'dtype', kind: 'Property', doc: 'Data type of the tensor.' },
    { label: 'device', kind: 'Property', doc: 'Device where this tensor is located.' },
    { label: 'ndim', kind: 'Property', doc: 'Number of dimensions.' },
    { label: 'size', kind: 'Method', doc: 'Returns the size of the self tensor.' },
    { label: 'numel', kind: 'Method', doc: 'Returns the total number of elements in the input tensor.' },
    { label: 'view', kind: 'Method', doc: 'Returns a new tensor with the same data but a different shape.' },
    { label: 'reshape', kind: 'Method', doc: 'Returns a tensor with the same data and number of elements.' },
    { label: 'squeeze', kind: 'Method', doc: 'Returns a tensor with all dimensions of size 1 removed.' },
    { label: 'unsqueeze', kind: 'Method', doc: 'Returns a new tensor with a dimension of size one inserted.' },
    { label: 'permute', kind: 'Method', doc: 'Returns a view of the original tensor with its dimensions permuted.' },
    { label: 'to', kind: 'Method', doc: 'Performs Tensor dtype and/or device conversion.' },
    { label: 'cpu', kind: 'Method', doc: 'Returns a copy of this object in CPU memory.' },
    { label: 'cuda', kind: 'Method', doc: 'Returns a copy of this object in CUDA memory.' },
    { label: 'detach', kind: 'Method', doc: 'Returns a new Tensor, detached from the current graph.' },
    { label: 'numpy', kind: 'Method', doc: 'Returns self tensor as a NumPy ndarray.' },
    { label: 'item', kind: 'Method', doc: 'Returns the value of this tensor as a standard Python number.' },
    { label: 'tolist', kind: 'Method', doc: 'Returns the tensor as a (nested) list.' },
    { label: 'backward', kind: 'Method', doc: 'Computes the gradient of current tensor wrt graph leaves.' },
    { label: 'clone', kind: 'Method', doc: 'Returns a copy of input.' },
    { label: 'mean', kind: 'Method', doc: 'Returns the mean value of all elements.' },
    { label: 'sum', kind: 'Method', doc: 'Returns the sum of all elements.' },
    { label: 'argmax', kind: 'Method', doc: 'Returns the indices of the maximum values along a dimension.' }
  ],
  'nn.Module': [
    { label: 'forward', kind: 'Method', doc: 'Define the computation performed at every call.' },
    { label: 'parameters', kind: 'Method', doc: 'Return an iterator over module parameters.' },
    { label: 'named_parameters', kind: 'Method', doc: 'Return an iterator over module parameters, yielding name and param.' },
    { label: 'state_dict', kind: 'Method', doc: 'Return a dictionary containing references to the whole state of the module.' },
    { label: 'load_state_dict', kind: 'Method', doc: 'Copy parameters and buffers from state_dict into this module.' },
    { label: 'train', kind: 'Method', doc: 'Set the module in training mode.' },
    { label: 'eval', kind: 'Method', doc: 'Set the module in evaluation mode.' },
    { label: 'to', kind: 'Method', doc: 'Move and/or cast the parameters and buffers.' },
    { label: 'zero_grad', kind: 'Method', doc: 'Reset gradients of all model parameters.' }
  ],
  tensorflow: [
    { label: 'keras', kind: 'Module', doc: 'Keras high-level API.' },
    { label: 'constant', kind: 'Function', doc: 'Creates a constant tensor.' },
    { label: 'Variable', kind: 'Class', doc: 'A mutable TensorFlow variable.' },
    { label: 'GradientTape', kind: 'Class', doc: 'Record operations for automatic differentiation.' }
  ],
  'tensorflow.keras': [
    { label: 'Sequential', kind: 'Class', doc: 'Groups a linear stack of layers into a tf.keras.Model.' },
    { label: 'layers', kind: 'Module', doc: 'Keras layers API.' },
    { label: 'models', kind: 'Module', doc: 'Keras models API.' },
    { label: 'optimizers', kind: 'Module', doc: 'Keras optimizers API.' },
    { label: 'losses', kind: 'Module', doc: 'Keras built-in loss functions.' }
  ],
  cv2: [
    { label: 'imread', kind: 'Function', doc: 'Loads an image from a file.' },
    { label: 'imwrite', kind: 'Function', doc: 'Saves an image to a specified file.' },
    { label: 'cvtColor', kind: 'Function', doc: 'Converts an image from one color space to another.' },
    { label: 'resize', kind: 'Function', doc: 'Resizes an image.' },
    { label: 'GaussianBlur', kind: 'Function', doc: 'Blurs an image using a Gaussian filter.' },
    { label: 'Canny', kind: 'Function', doc: 'Finds edges in an image using the Canny algorithm.' }
  ],
  math: [
    { label: 'sqrt', kind: 'Function', signature: 'sqrt(x)', doc: 'Return the square root of x.' },
    { label: 'pow', kind: 'Function', signature: 'pow(x, y)', doc: 'Return x raised to the power y.' },
    { label: 'floor', kind: 'Function', doc: 'Return the floor of x as an Integral.' },
    { label: 'ceil', kind: 'Function', doc: 'Return the ceiling of x as an Integral.' },
    { label: 'fabs', kind: 'Function', doc: 'Return the absolute value of the float x.' },
    { label: 'factorial', kind: 'Function', doc: 'Find n!.' },
    { label: 'comb', kind: 'Function', doc: 'Number of ways to choose k items from n items without repetition.' },
    { label: 'perm', kind: 'Function', doc: 'Number of ways to choose k items from n items with order.' },
    { label: 'gcd', kind: 'Function', signature: 'gcd(*integers)', doc: 'Greatest Common Divisor.' },
    { label: 'lcm', kind: 'Function', signature: 'lcm(*integers)', doc: 'Least Common Multiple.' },
    { label: 'isqrt', kind: 'Function', doc: 'Return the integer part of the square root of n.' },
    { label: 'log', kind: 'Function', signature: 'log(x[, base])', doc: 'Return the logarithm of x to the given base (default e).' },
    { label: 'log2', kind: 'Function', doc: 'Return the base-2 logarithm of x.' },
    { label: 'log10', kind: 'Function', doc: 'Return the base-10 logarithm of x.' },
    { label: 'exp', kind: 'Function', doc: 'Return e raised to the power x.' },
    { label: 'sin', kind: 'Function', doc: 'Return the sine of x (measured in radians).' },
    { label: 'cos', kind: 'Function', doc: 'Return the cosine of x (measured in radians).' },
    { label: 'tan', kind: 'Function', doc: 'Return the tangent of x (measured in radians).' },
    { label: 'radians', kind: 'Function', doc: 'Convert angle x from degrees to radians.' },
    { label: 'degrees', kind: 'Function', doc: 'Convert angle x from radians to degrees.' },
    { label: 'pi', kind: 'Constant', doc: 'The mathematical constant pi = 3.141592653589793.' },
    { label: 'e', kind: 'Constant', doc: 'The mathematical constant e = 2.718281828459045.' },
    { label: 'inf', kind: 'Constant', doc: 'A floating-point positive infinity.' }
  ],
  os: [
    { label: 'path', kind: 'Module', doc: 'Common pathname manipulations.' },
    { label: 'listdir', kind: 'Function', doc: 'Return a list containing the names of the entries in the directory.' },
    { label: 'mkdir', kind: 'Function', doc: 'Create a directory named path.' },
    { label: 'makedirs', kind: 'Function', doc: 'Recursive directory creation function.' },
    { label: 'remove', kind: 'Function', doc: 'Remove (delete) the file path.' },
    { label: 'rename', kind: 'Function', doc: 'Rename the file or directory src to dst.' },
    { label: 'getcwd', kind: 'Function', doc: 'Return a string representing the current working directory.' },
    { label: 'walk', kind: 'Function', doc: 'Generate file names in a directory tree.' },
    { label: 'environ', kind: 'Variable', doc: 'A mapping object representing the string environment.' },
    { label: 'environ.get', kind: 'Function', doc: 'Get environment variable.' }
  ],
  'os.path': [
    { label: 'join', kind: 'Function', doc: 'Join two or more pathname components intelligently.' },
    { label: 'exists', kind: 'Function', doc: 'Test whether a path exists.' },
    { label: 'isfile', kind: 'Function', doc: 'Return True if path is an existing regular file.' },
    { label: 'isdir', kind: 'Function', doc: 'Return True if path is an existing directory.' },
    { label: 'basename', kind: 'Function', doc: 'Return the base name of pathname path.' },
    { label: 'dirname', kind: 'Function', doc: 'Return the directory name of pathname path.' },
    { label: 'splitext', kind: 'Function', doc: 'Split the pathname path into a pair (root, ext).' },
    { label: 'abspath', kind: 'Function', doc: 'Return a normalized absolutized version of pathname.' }
  ],
  sys: [
    { label: 'argv', kind: 'Variable', doc: 'The list of command line arguments passed to a Python script.' },
    { label: 'stdin', kind: 'Variable', doc: 'Standard input file object.' },
    { label: 'stdout', kind: 'Variable', doc: 'Standard output file object.' },
    { label: 'stderr', kind: 'Variable', doc: 'Standard error file object.' },
    { label: 'stdin.read', kind: 'Function', doc: 'Read all input from standard input.' },
    { label: 'stdin.readline', kind: 'Function', doc: 'Read one line from standard input.' },
    { label: 'exit', kind: 'Function', doc: 'Exit the interpreter by raising SystemExit(status).' },
    { label: 'setrecursionlimit', kind: 'Function', doc: 'Set the maximum depth of the Python interpreter stack.' },
    { label: 'maxsize', kind: 'Constant', doc: 'Largest positive integer supported by the platform Py_ssize_t.' }
  ],
  json: [
    { label: 'loads', kind: 'Function', signature: 'loads(s, **kw)', doc: 'Deserialize s (a str, bytes or bytearray instance containing JSON) to a Python object.' },
    { label: 'dumps', kind: 'Function', signature: 'dumps(obj, *, indent=None, sort_keys=False)', doc: 'Serialize obj to a JSON formatted str.' },
    { label: 'load', kind: 'Function', signature: 'load(fp, **kw)', doc: 'Deserialize fp (a .read()-supporting file-like object) to a Python object.' },
    { label: 'dump', kind: 'Function', signature: 'dump(obj, fp, *, indent=None)', doc: 'Serialize obj as a JSON formatted stream to fp.' }
  ],
  re: [
    { label: 'match', kind: 'Function', signature: 'match(pattern, string, flags=0)', doc: 'Try to apply the pattern at the start of the string.' },
    { label: 'search', kind: 'Function', signature: 'search(pattern, string, flags=0)', doc: 'Scan through string looking for a match to the pattern.' },
    { label: 'findall', kind: 'Function', signature: 'findall(pattern, string, flags=0)', doc: 'Return a list of all non-overlapping matches in the string.' },
    { label: 'finditer', kind: 'Function', doc: 'Return an iterator yielding match objects.' },
    { label: 'sub', kind: 'Function', signature: 'sub(pattern, repl, string, count=0, flags=0)', doc: 'Replace occurrences of pattern in string with repl.' },
    { label: 'split', kind: 'Function', doc: 'Split string by the occurrences of pattern.' },
    { label: 'compile', kind: 'Function', doc: 'Compile a regular expression pattern into a Pattern object.' },
    { label: 'IGNORECASE', kind: 'Constant', doc: 'Perform case-insensitive matching (re.I).' },
    { label: 'MULTILINE', kind: 'Constant', doc: 'Multiline matching mode (re.M).' }
  ],
  Pattern: [
    { label: 'match', kind: 'Method', doc: 'Match pattern at the start of string.' },
    { label: 'fullmatch', kind: 'Method', doc: 'Match pattern against the whole string.' },
    { label: 'search', kind: 'Method', doc: 'Scan through string looking for a match.' },
    { label: 'findall', kind: 'Method', doc: 'Return all non-overlapping matches.' },
    { label: 'finditer', kind: 'Method', doc: 'Return iterator of match objects.' },
    { label: 'split', kind: 'Method', doc: 'Split string by pattern.' },
    { label: 'sub', kind: 'Method', doc: 'Substitute matches.' }
  ],
  random: [
    { label: 'randint', kind: 'Function', signature: 'randint(a, b)', doc: 'Return random integer in range [a, b], including both end points.' },
    { label: 'randrange', kind: 'Function', doc: 'Choose a random item from range(start, stop[, step]).' },
    { label: 'random', kind: 'Function', doc: 'Return random float in [0.0, 1.0).' },
    { label: 'uniform', kind: 'Function', doc: 'Get a random number in the range [a, b).' },
    { label: 'choice', kind: 'Function', doc: 'Choose a random element from a non-empty sequence.' },
    { label: 'choices', kind: 'Function', doc: 'Return a k sized list of population elements chosen with replacement.' },
    { label: 'sample', kind: 'Function', doc: 'Chooses k unique random elements from a population sequence.' },
    { label: 'shuffle', kind: 'Function', doc: 'Shuffle list x in place.' },
    { label: 'seed', kind: 'Function', doc: 'Initialize internal state of the random number generator.' }
  ],
  datetime: [
    { label: 'datetime', kind: 'Class', doc: 'A combination of a date and a time.' },
    { label: 'date', kind: 'Class', doc: 'An idealized naive date (year, month, day).' },
    { label: 'time', kind: 'Class', doc: 'An idealized time, independent of any particular day.' },
    { label: 'timedelta', kind: 'Class', doc: 'A duration expressing the difference between two dates/times.' },
    { label: 'timezone', kind: 'Class', doc: 'Fixed offset from UTC.' }
  ],
  collections: [
    { label: 'Counter', kind: 'Class', doc: 'Dict subclass for counting hashable objects.' },
    { label: 'defaultdict', kind: 'Class', doc: 'Dict subclass that calls a factory function to supply missing values.' },
    { label: 'deque', kind: 'Class', doc: 'Double-ended queue with O(1) appends and pops from either end.' },
    { label: 'OrderedDict', kind: 'Class', doc: 'Dictionary that remembers the order entries were added.' },
    { label: 'namedtuple', kind: 'Function', doc: 'Returns a new subclass of tuple with named fields.' },
    { label: 'ChainMap', kind: 'Class', doc: 'Groups multiple dicts into a single updatable view.' }
  ],
  itertools: [
    { label: 'permutations', kind: 'Function', doc: 'Return successive r length permutations of elements.' },
    { label: 'combinations', kind: 'Function', doc: 'Return r length subsequences of elements.' },
    { label: 'combinations_with_replacement', kind: 'Function', doc: 'Return r length subsequences allowing individual elements to be repeated.' },
    { label: 'product', kind: 'Function', doc: 'Cartesian product of input iterables.' },
    { label: 'accumulate', kind: 'Function', doc: 'Make an iterator that returns accumulated sums or binary function results.' },
    { label: 'chain', kind: 'Function', doc: 'Make an iterator that returns elements from the first iterable until exhausted, then next.' },
    { label: 'groupby', kind: 'Function', doc: 'Make an iterator that returns consecutive keys and groups.' },
    { label: 'islice', kind: 'Function', doc: 'Make an iterator that returns selected elements from the iterable.' },
    { label: 'cycle', kind: 'Function', doc: 'Make an iterator returning elements from the iterable indefinitely.' },
    { label: 'repeat', kind: 'Function', doc: 'Make an iterator that returns object over and over again.' }
  ],
  functools: [
    { label: 'lru_cache', kind: 'Function', doc: 'Decorator to wrap a function with a memoizing callable.' },
    { label: 'cache', kind: 'Function', doc: 'Simple lightweight unbounded function cache (memoize).' },
    { label: 'reduce', kind: 'Function', doc: 'Apply a function of two arguments cumulatively to the items of an iterable.' },
    { label: 'partial', kind: 'Function', doc: 'Return a new partial object with frozen arguments.' },
    { label: 'cmp_to_key', kind: 'Function', doc: 'Convert an old-style comparison function to a key function.' },
    { label: 'wraps', kind: 'Function', doc: 'Decorator factory to update wrapper function metadata.' }
  ],
  heapq: [
    { label: 'heappush', kind: 'Function', signature: 'heappush(heap, item)', doc: 'Push the value item onto the heap, maintaining the heap invariant.' },
    { label: 'heappop', kind: 'Function', signature: 'heappop(heap)', doc: 'Pop and return the smallest item from the heap.' },
    { label: 'heapify', kind: 'Function', signature: 'heapify(x)', doc: 'Transform list x into a heap, in-place, in O(len(x)) time.' },
    { label: 'heappushpop', kind: 'Function', doc: 'Push item on the heap, then pop and return the smallest item.' },
    { label: 'nlargest', kind: 'Function', doc: 'Return a list with the n largest elements.' },
    { label: 'nsmallest', kind: 'Function', doc: 'Return a list with the n smallest elements.' }
  ],
  bisect: [
    { label: 'bisect_left', kind: 'Function', signature: 'bisect_left(a, x, lo=0, hi=len(a))', doc: 'Locate the insertion point for x in a to maintain sorted order (leftmost).' },
    { label: 'bisect_right', kind: 'Function', signature: 'bisect_right(a, x, lo=0, hi=len(a))', doc: 'Locate the insertion point for x in a to maintain sorted order (rightmost).' },
    { label: 'insort_left', kind: 'Function', doc: 'Insert x in a in sorted order.' },
    { label: 'insort_right', kind: 'Function', doc: 'Insert x in a in sorted order.' }
  ],
  pathlib: [
    { label: 'Path', kind: 'Class', doc: 'PurePath subclass that can make system calls.' },
    { label: 'PurePath', kind: 'Class', doc: 'Base class for manipulating paths without I/O.' }
  ],
  Path: [
    { label: 'exists', kind: 'Method', doc: 'Whether this path exists.' },
    { label: 'is_file', kind: 'Method', doc: 'Whether this path is a regular file.' },
    { label: 'is_dir', kind: 'Method', doc: 'Whether this path is a directory.' },
    { label: 'mkdir', kind: 'Method', doc: 'Create a new directory at this given path.' },
    { label: 'read_text', kind: 'Method', doc: 'Open the file in text mode, read it, and close the file.' },
    { label: 'write_text', kind: 'Method', doc: 'Open the file in text mode, write to it, and close the file.' },
    { label: 'glob', kind: 'Method', doc: 'Iterate over this subtree and yield all existing files matching pattern.' },
    { label: 'rglob', kind: 'Method', doc: 'Recursively yield all existing files matching pattern.' },
    { label: 'iterdir', kind: 'Method', doc: 'Yield path objects of the directory contents.' },
    { label: 'resolve', kind: 'Method', doc: 'Make the path absolute, resolving any symlinks.' },
    { label: 'parent', kind: 'Property', doc: 'The logical parent of the path.' },
    { label: 'name', kind: 'Property', doc: 'The final path component, if any.' },
    { label: 'stem', kind: 'Property', doc: 'The final path component, minus its last suffix.' },
    { label: 'suffix', kind: 'Property', doc: 'The final component last suffix, if any.' }
  ],
  csv: [
    { label: 'reader', kind: 'Function', doc: 'Return a reader object which will iterate over lines in csvfile.' },
    { label: 'writer', kind: 'Function', doc: 'Return a writer object responsible for converting user data into delimited strings.' },
    { label: 'DictReader', kind: 'Class', doc: 'Create an object that operates like a regular reader but maps rows to dicts.' },
    { label: 'DictWriter', kind: 'Class', doc: 'Create an object that maps dictionaries onto output rows.' }
  ],
  time: [
    { label: 'time', kind: 'Function', doc: 'Return the time in seconds since the epoch as a floating point number.' },
    { label: 'sleep', kind: 'Function', doc: 'Delay execution for a given number of seconds.' },
    { label: 'perf_counter', kind: 'Function', doc: 'Return the value of a performance counter with the highest available resolution.' },
    { label: 'strftime', kind: 'Function', doc: 'Convert a tuple or struct_time to a string.' }
  ],
  sqlite3: [
    { label: 'connect', kind: 'Function', signature: 'connect(database, timeout=5.0)', doc: 'Opens a connection to the SQLite database file.' },
    { label: 'Row', kind: 'Class', doc: 'Provides highly optimized row factory for Cursor.' }
  ],
  Connection: [
    { label: 'cursor', kind: 'Method', doc: 'Return a Cursor for the connection.' },
    { label: 'commit', kind: 'Method', doc: 'Commit any pending transaction to the database.' },
    { label: 'rollback', kind: 'Method', doc: 'Roll back to the start of any pending transaction.' },
    { label: 'close', kind: 'Method', doc: 'Close the database connection.' },
    { label: 'execute', kind: 'Method', doc: 'Execute a SQL statement directly.' }
  ],
  Cursor: [
    { label: 'execute', kind: 'Method', doc: 'Execute a SQL statement.' },
    { label: 'executemany', kind: 'Method', doc: 'Prepare and execute a SQL query against all parameter sequences.' },
    { label: 'fetchone', kind: 'Method', doc: 'Fetch the next row of a query result set.' },
    { label: 'fetchmany', kind: 'Method', doc: 'Fetch the next set of rows of a query result.' },
    { label: 'fetchall', kind: 'Method', doc: 'Fetch all (remaining) rows of a query result.' },
    { label: 'close', kind: 'Method', doc: 'Close the cursor now.' },
    { label: 'description', kind: 'Property', doc: 'Column names of the last query.' },
    { label: 'lastrowid', kind: 'Property', doc: 'Row ID of the last modified row.' },
    { label: 'rowcount', kind: 'Property', doc: 'Number of rows modified by the last execute().' }
  ],
  threading: [
    { label: 'Thread', kind: 'Class', doc: 'Class that represents a single thread of control.' },
    { label: 'Lock', kind: 'Class', doc: 'Primitive lock object.' },
    { label: 'RLock', kind: 'Class', doc: 'Reentrant lock object.' },
    { label: 'Event', kind: 'Class', doc: 'Simple event object for thread signaling.' },
    { label: 'Semaphore', kind: 'Class', doc: 'Semaphore synchronization primitive.' }
  ],
  multiprocessing: [
    { label: 'Process', kind: 'Class', doc: 'Process object representing an activity run in a separate process.' },
    { label: 'Pool', kind: 'Class', doc: 'A process pool object which controls a pool of worker processes.' },
    { label: 'Queue', kind: 'Class', doc: 'Process-safe FIFO queue.' },
    { label: 'cpu_count', kind: 'Function', doc: 'Return the number of CPUs in the system.' }
  ],
  queue: [
    { label: 'Queue', kind: 'Class', doc: 'Constructor for a FIFO queue.' },
    { label: 'LifoQueue', kind: 'Class', doc: 'Constructor for a LIFO queue.' },
    { label: 'PriorityQueue', kind: 'Class', doc: 'Constructor for a priority queue.' }
  ],
  string: [
    { label: 'ascii_lowercase', kind: 'Constant', doc: 'The lowercase letters "abcdefghijklmnopqrstuvwxyz".' },
    { label: 'ascii_uppercase', kind: 'Constant', doc: 'The uppercase letters "ABCDEFGHIJKLMNOPQRSTUVWXYZ".' },
    { label: 'ascii_letters', kind: 'Constant', doc: 'Concatenation of ascii_lowercase and ascii_uppercase.' },
    { label: 'digits', kind: 'Constant', doc: 'The string "0123456789".' },
    { label: 'punctuation', kind: 'Constant', doc: 'String of ASCII characters considered punctuation.' }
  ],
  statistics: [
    { label: 'mean', kind: 'Function', doc: 'Return the sample arithmetic mean of data.' },
    { label: 'median', kind: 'Function', doc: 'Return the median (middle value) of numeric data.' },
    { label: 'mode', kind: 'Function', doc: 'Return the single most common data point.' },
    { label: 'stdev', kind: 'Function', doc: 'Return the sample standard deviation.' },
    { label: 'variance', kind: 'Function', doc: 'Return the sample variance of data.' }
  ],
  fractions: [
    { label: 'Fraction', kind: 'Class', doc: 'Rational number class.' }
  ],
  decimal: [
    { label: 'Decimal', kind: 'Class', doc: 'Construct a new Decimal object.' },
    { label: 'getcontext', kind: 'Function', doc: 'Return the current context for the active thread.' }
  ],
  hashlib: [
    { label: 'sha256', kind: 'Function', doc: 'Return a sha256 hash object.' },
    { label: 'md5', kind: 'Function', doc: 'Return an md5 hash object.' }
  ],
  copy: [
    { label: 'copy', kind: 'Function', doc: 'Shallow copy operation.' },
    { label: 'deepcopy', kind: 'Function', doc: 'Deep copy operation.' }
  ],
  pprint: [
    { label: 'pprint', kind: 'Function', doc: 'Print the formatted representation of object.' },
    { label: 'pformat', kind: 'Function', doc: 'Format a Python object into a pretty-printed string.' }
  ],
  io: [
    { label: 'StringIO', kind: 'Class', doc: 'Text I/O implementation using an in-memory buffer.' },
    { label: 'BytesIO', kind: 'Class', doc: 'Buffered I/O implementation using an in-memory bytes buffer.' }
  ],
  logging: [
    { label: 'basicConfig', kind: 'Function', doc: 'Do basic configuration for the logging system.' },
    { label: 'getLogger', kind: 'Function', doc: 'Return a logger with the specified name.' },
    { label: 'info', kind: 'Function', doc: 'Log a message with severity INFO.' },
    { label: 'warning', kind: 'Function', doc: 'Log a message with severity WARNING.' },
    { label: 'error', kind: 'Function', doc: 'Log a message with severity ERROR.' },
    { label: 'INFO', kind: 'Constant', doc: 'Logging level INFO (20).' },
    { label: 'DEBUG', kind: 'Constant', doc: 'Logging level DEBUG (10).' }
  ],
  argparse: [
    { label: 'ArgumentParser', kind: 'Class', doc: 'Object for parsing command line strings into Python objects.' }
  ],
  unittest: [
    { label: 'TestCase', kind: 'Class', doc: 'A class whose instances are single test cases.' },
    { label: 'main', kind: 'Function', doc: 'A command-line program that runs a set of tests.' }
  ],
  typing: [
    { label: 'List', kind: 'Type', doc: 'Generic version of list.' },
    { label: 'Dict', kind: 'Type', doc: 'Generic version of dict.' },
    { label: 'Tuple', kind: 'Type', doc: 'Tuple type; Tuple[X, Y] is a 2-tuple.' },
    { label: 'Set', kind: 'Type', doc: 'Generic version of set.' },
    { label: 'Optional', kind: 'Type', doc: 'Optional[X] is equivalent to Union[X, None].' },
    { label: 'Union', kind: 'Type', doc: 'Union type; Union[X, Y] means either X or Y.' },
    { label: 'Any', kind: 'Type', doc: 'Special type indicating an unconstrained type.' },
    { label: 'Callable', kind: 'Type', doc: 'Callable type; Callable[[Arg1, Arg2], ReturnType].' },
    { label: 'Iterable', kind: 'Type', doc: 'Generic version of collections.abc.Iterable.' },
    { label: 'Sequence', kind: 'Type', doc: 'Generic version of collections.abc.Sequence.' }
  ],
  shutil: [
    { label: 'copy', kind: 'Function', doc: 'Copy data and mode bits.' },
    { label: 'copytree', kind: 'Function', doc: 'Recursively copy a directory tree.' },
    { label: 'rmtree', kind: 'Function', doc: 'Recursively delete a directory tree.' },
    { label: 'move', kind: 'Function', doc: 'Recursively move a file or directory to another location.' }
  ],
  requests: [
    { label: 'get', kind: 'Function', doc: 'Sends a GET request.' },
    { label: 'post', kind: 'Function', doc: 'Sends a POST request.' },
    { label: 'put', kind: 'Function', doc: 'Sends a PUT request.' },
    { label: 'delete', kind: 'Function', doc: 'Sends a DELETE request.' }
  ],
  flask: [
    { label: 'Flask', kind: 'Class', doc: 'The flask object implements a WSGI application.' },
    { label: 'jsonify', kind: 'Function', doc: 'Serialize given arguments as JSON response.' },
    { label: 'request', kind: 'Variable', doc: 'The current HTTP request context object.' },
    { label: 'render_template', kind: 'Function', doc: 'Render a template from the templates folder.' }
  ],
  'urllib.request': [
    { label: 'urlopen', kind: 'Function', doc: 'Open the URL url, which can be either a string or a Request object.' },
    { label: 'Request', kind: 'Class', doc: 'An abstraction of a URL request.' }
  ],
  // Built-in Python type members
  list: [
    { label: 'append', kind: 'Method', signature: 'append(object)', doc: 'Append object to the end of the list.' },
    { label: 'extend', kind: 'Method', signature: 'extend(iterable)', doc: 'Extend list by appending elements from the iterable.' },
    { label: 'insert', kind: 'Method', signature: 'insert(index, object)', doc: 'Insert object before index.' },
    { label: 'remove', kind: 'Method', signature: 'remove(value)', doc: 'Remove first occurrence of value.' },
    { label: 'pop', kind: 'Method', signature: 'pop(index=-1)', doc: 'Remove and return item at index (default last).' },
    { label: 'clear', kind: 'Method', doc: 'Remove all items from list.' },
    { label: 'index', kind: 'Method', doc: 'Return first index of value.' },
    { label: 'count', kind: 'Method', doc: 'Return number of occurrences of value.' },
    { label: 'sort', kind: 'Method', signature: 'sort(*, key=None, reverse=False)', doc: 'Sort the list in ascending order in-place.' },
    { label: 'reverse', kind: 'Method', doc: 'Reverse *IN PLACE*.' },
    { label: 'copy', kind: 'Method', doc: 'Return a shallow copy of the list.' }
  ],
  str: [
    { label: 'split', kind: 'Method', signature: 'split(sep=None, maxsplit=-1)', doc: 'Return a list of the substrings in the string.' },
    { label: 'rsplit', kind: 'Method', doc: 'Return a list of the substrings, splitting from the right.' },
    { label: 'splitlines', kind: 'Method', doc: 'Return a list of the lines in the string.' },
    { label: 'join', kind: 'Method', signature: 'join(iterable)', doc: 'Concatenate any number of strings.' },
    { label: 'strip', kind: 'Method', doc: 'Return a copy of the string with leading and trailing whitespace removed.' },
    { label: 'lstrip', kind: 'Method', doc: 'Return a copy of the string with leading whitespace removed.' },
    { label: 'rstrip', kind: 'Method', doc: 'Return a copy of the string with trailing whitespace removed.' },
    { label: 'replace', kind: 'Method', signature: 'replace(old, new, count=-1)', doc: 'Return a copy with all occurrences of substring old replaced by new.' },
    { label: 'find', kind: 'Method', doc: 'Return lowest index in S where substring sub is found, or -1.' },
    { label: 'rfind', kind: 'Method', doc: 'Return highest index in S where substring sub is found, or -1.' },
    { label: 'index', kind: 'Method', doc: 'Return lowest index where sub is found; raises ValueError if not found.' },
    { label: 'count', kind: 'Method', doc: 'Return number of non-overlapping occurrences of substring sub.' },
    { label: 'startswith', kind: 'Method', doc: 'Return True if S starts with the specified prefix.' },
    { label: 'endswith', kind: 'Method', doc: 'Return True if S ends with the specified suffix.' },
    { label: 'lower', kind: 'Method', doc: 'Return a copy of the string converted to lowercase.' },
    { label: 'upper', kind: 'Method', doc: 'Return a copy of the string converted to uppercase.' },
    { label: 'title', kind: 'Method', doc: 'Return a version of the string where each word is titlecased.' },
    { label: 'capitalize', kind: 'Method', doc: 'Return a capitalized version of the string.' },
    { label: 'isalpha', kind: 'Method', doc: 'Return True if all characters in the string are alphabetic.' },
    { label: 'isdigit', kind: 'Method', doc: 'Return True if all characters in the string are digits.' },
    { label: 'isalnum', kind: 'Method', doc: 'Return True if all characters are alphanumeric.' },
    { label: 'isspace', kind: 'Method', doc: 'Return True if all characters are whitespace.' },
    { label: 'format', kind: 'Method', doc: 'Return a formatted version of S.' },
    { label: 'encode', kind: 'Method', doc: 'Encode the string using the codec registered for encoding.' },
    { label: 'zfill', kind: 'Method', doc: 'Pad a numeric string with zeros on the left.' }
  ],
  dict: [
    { label: 'get', kind: 'Method', signature: 'get(key, default=None)', doc: 'Return the value for key if key is in the dictionary, else default.' },
    { label: 'keys', kind: 'Method', doc: 'Return a set-like object providing a view on the dict keys.' },
    { label: 'values', kind: 'Method', doc: 'Return an object providing a view on the dict values.' },
    { label: 'items', kind: 'Method', doc: 'Return a set-like object providing a view on (key, value) pairs.' },
    { label: 'update', kind: 'Method', doc: 'Update the dictionary with the key/value pairs from other.' },
    { label: 'pop', kind: 'Method', doc: 'Remove specified key and return the corresponding value.' },
    { label: 'popitem', kind: 'Method', doc: 'Remove and return a (key, value) pair as a 2-tuple (LIFO).' },
    { label: 'setdefault', kind: 'Method', doc: 'Insert key with a value of default if key is not in the dictionary.' },
    { label: 'clear', kind: 'Method', doc: 'Remove all items from the dictionary.' },
    { label: 'copy', kind: 'Method', doc: 'Return a shallow copy of the dictionary.' }
  ],
  set: [
    { label: 'add', kind: 'Method', doc: 'Add an element to a set.' },
    { label: 'remove', kind: 'Method', doc: 'Remove an element from a set; must be a member.' },
    { label: 'discard', kind: 'Method', doc: 'Remove an element from a set if it is a member.' },
    { label: 'pop', kind: 'Method', doc: 'Remove and return an arbitrary set element.' },
    { label: 'clear', kind: 'Method', doc: 'Remove all elements from this set.' },
    { label: 'union', kind: 'Method', doc: 'Return the union of sets as a new set.' },
    { label: 'intersection', kind: 'Method', doc: 'Return the intersection of two sets as a new set.' },
    { label: 'difference', kind: 'Method', doc: 'Return the difference of two or more sets as a new set.' },
    { label: 'symmetric_difference', kind: 'Method', doc: 'Return the symmetric difference of two sets.' },
    { label: 'issubset', kind: 'Method', doc: 'Report whether another set contains this set.' },
    { label: 'issuperset', kind: 'Method', doc: 'Report whether this set contains another set.' },
    { label: 'update', kind: 'Method', doc: 'Update a set with the union of itself and others.' },
    { label: 'copy', kind: 'Method', doc: 'Return a shallow copy of a set.' }
  ],
  TextIO: [
    { label: 'read', kind: 'Method', doc: 'Read at most size characters from stream (all if omitted).' },
    { label: 'readline', kind: 'Method', doc: 'Read until newline or EOF.' },
    { label: 'readlines', kind: 'Method', doc: 'Return a list of lines from the stream.' },
    { label: 'write', kind: 'Method', doc: 'Write string s to stream and return number of characters written.' },
    { label: 'writelines', kind: 'Method', doc: 'Write a list of lines to stream.' },
    { label: 'seek', kind: 'Method', doc: 'Change stream position.' },
    { label: 'tell', kind: 'Method', doc: 'Return current stream position.' },
    { label: 'flush', kind: 'Method', doc: 'Flush write buffers, if applicable.' },
    { label: 'close', kind: 'Method', doc: 'Flush and close the IO object.' }
  ]
};

// Conventional default aliases (used as fallback when variable type isn't explicitly inferred)
PY_MEMBERS.np = PY_MEMBERS.numpy;
PY_MEMBERS.pd = PY_MEMBERS.pandas;
PY_MEMBERS.plt = PY_MEMBERS['matplotlib.pyplot'];
PY_MEMBERS.sns = PY_MEMBERS.seaborn;
PY_MEMBERS.df = PY_MEMBERS.DataFrame;
PY_MEMBERS.model_selection = PY_MEMBERS['sklearn.model_selection'];
PY_MEMBERS.metrics = PY_MEMBERS['sklearn.metrics'];
PY_MEMBERS.linear_model = PY_MEMBERS['sklearn.linear_model'];
PY_MEMBERS.ensemble = PY_MEMBERS['sklearn.ensemble'];
PY_MEMBERS.preprocessing = PY_MEMBERS['sklearn.preprocessing'];
PY_MEMBERS.tree = PY_MEMBERS['sklearn.tree'];
PY_MEMBERS.cluster = PY_MEMBERS['sklearn.cluster'];
PY_MEMBERS.svm = PY_MEMBERS['sklearn.svm'];
PY_MEMBERS.neighbors = PY_MEMBERS['sklearn.neighbors'];
PY_MEMBERS.naive_bayes = PY_MEMBERS['sklearn.naive_bayes'];
PY_MEMBERS.decomposition = PY_MEMBERS['sklearn.decomposition'];
PY_MEMBERS.impute = PY_MEMBERS['sklearn.impute'];
PY_MEMBERS.pipeline = PY_MEMBERS['sklearn.pipeline'];
PY_MEMBERS.datasets = PY_MEMBERS['sklearn.datasets'];
PY_MEMBERS.nn = PY_MEMBERS['torch.nn'];
PY_MEMBERS.optim = PY_MEMBERS['torch.optim'];
PY_MEMBERS['np.random'] = PY_MEMBERS['numpy.random'];
PY_MEMBERS['np.linalg'] = PY_MEMBERS['numpy.linalg'];
PY_MEMBERS.model = PY_MEMBERS.estimator;
PY_MEMBERS.clf = PY_MEMBERS.estimator;
PY_MEMBERS.reg = PY_MEMBERS.estimator;
PY_MEMBERS.lr = PY_MEMBERS.estimator;
PY_MEMBERS.rf = PY_MEMBERS.estimator;
PY_MEMBERS.scaler = PY_MEMBERS.estimator;

export const PY_BUILTINS = [
  { label: 'True', kind: 'Keyword', doc: 'Boolean true singleton.' },
  { label: 'False', kind: 'Keyword', doc: 'Boolean false singleton.' },
  { label: 'None', kind: 'Keyword', doc: 'The sole value of the type NoneType.' },
  { label: 'print', kind: 'Function', signature: 'print(*values, sep=" ", end="\\n", file=sys.stdout, flush=False)', doc: 'Print objects to the text stream file.' },
  { label: 'len', kind: 'Function', signature: 'len(obj)', doc: 'Return the number of items in a container.' },
  { label: 'range', kind: 'Function', signature: 'range(start, stop[, step])', doc: 'Return an immutable sequence of numbers.' },
  { label: 'input', kind: 'Function', signature: 'input(prompt="")', doc: 'Read a string from standard input.' },
  { label: 'enumerate', kind: 'Function', signature: 'enumerate(iterable, start=0)', doc: 'Return an enumerate object yielding (index, value) pairs.' },
  { label: 'zip', kind: 'Function', signature: 'zip(*iterables, strict=False)', doc: 'Iterate over several iterables in parallel.' },
  { label: 'sum', kind: 'Function', signature: 'sum(iterable, start=0)', doc: 'Sum of start and the items of an iterable.' },
  { label: 'sorted', kind: 'Function', signature: 'sorted(iterable, /, *, key=None, reverse=False)', doc: 'Return a new sorted list from the items in iterable.' },
  { label: 'reversed', kind: 'Function', signature: 'reversed(seq)', doc: 'Return a reverse iterator.' },
  { label: 'map', kind: 'Function', signature: 'map(func, *iterables)', doc: 'Apply func to every item of iterable.' },
  { label: 'filter', kind: 'Function', signature: 'filter(function, iterable)', doc: 'Construct an iterator from elements for which function returns true.' },
  { label: 'any', kind: 'Function', signature: 'any(iterable)', doc: 'Return True if any element of the iterable is true.' },
  { label: 'all', kind: 'Function', signature: 'all(iterable)', doc: 'Return True if all elements of the iterable are true.' },
  { label: 'min', kind: 'Function', signature: 'min(iterable, *[, key, default])', doc: 'Return the smallest item in an iterable or smallest of two or more arguments.' },
  { label: 'max', kind: 'Function', signature: 'max(iterable, *[, key, default])', doc: 'Return the largest item in an iterable or largest of two or more arguments.' },
  { label: 'abs', kind: 'Function', signature: 'abs(x)', doc: 'Return the absolute value of a number.' },
  { label: 'round', kind: 'Function', signature: 'round(number, ndigits=None)', doc: 'Round a number to a given precision in decimal digits.' },
  { label: 'pow', kind: 'Function', signature: 'pow(base, exp, mod=None)', doc: 'Return base to the power exp (optional modulo mod).' },
  { label: 'divmod', kind: 'Function', signature: 'divmod(a, b)', doc: 'Return the tuple (a // b, a % b).' },
  { label: 'ord', kind: 'Function', signature: 'ord(c)', doc: 'Return the Unicode code point for a one-character string.' },
  { label: 'chr', kind: 'Function', signature: 'chr(i)', doc: 'Return the string representing a character whose Unicode code point is i.' },
  { label: 'bin', kind: 'Function', signature: 'bin(x)', doc: 'Convert an integer number to a binary string prefixed with "0b".' },
  { label: 'hex', kind: 'Function', signature: 'hex(x)', doc: 'Convert an integer number to a lowercase hexadecimal string.' },
  { label: 'oct', kind: 'Function', signature: 'oct(x)', doc: 'Convert an integer number to an octal string.' },
  { label: 'iter', kind: 'Function', signature: 'iter(object[, sentinel])', doc: 'Return an iterator object.' },
  { label: 'next', kind: 'Function', signature: 'next(iterator[, default])', doc: 'Retrieve the next item from the iterator.' },
  { label: 'open', kind: 'Function', signature: 'open(file, mode="r", buffering=-1, encoding=None)', doc: 'Open file and return a corresponding file object.' },
  { label: 'isinstance', kind: 'Function', signature: 'isinstance(obj, class_or_tuple)', doc: 'Return whether an object is an instance of a class or subclass.' },
  { label: 'issubclass', kind: 'Function', signature: 'issubclass(cls, class_or_tuple)', doc: 'Return whether cls is a derived from another class.' },
  { label: 'hasattr', kind: 'Function', signature: 'hasattr(obj, name)', doc: 'Return whether the object has an attribute with the given name.' },
  { label: 'getattr', kind: 'Function', signature: 'getattr(obj, name[, default])', doc: 'Get a named attribute from an object.' },
  { label: 'setattr', kind: 'Function', signature: 'setattr(obj, name, value)', doc: 'Sets the named attribute on the given object to the specified value.' },
  { label: 'dir', kind: 'Function', signature: 'dir([object])', doc: 'Return list of attributes of the object.' },
  { label: 'type', kind: 'Function', signature: 'type(object)', doc: 'Return the type of an object.' },
  { label: 'id', kind: 'Function', doc: 'Return the identity of an object.' },
  { label: 'hash', kind: 'Function', doc: 'Return the hash value of the object.' },
  { label: 'repr', kind: 'Function', doc: 'Return a string containing a printable representation of an object.' },
  { label: 'callable', kind: 'Function', doc: 'Return True if the object argument appears callable.' },
  { label: 'super', kind: 'Function', doc: 'Return a proxy object that delegates method calls to a parent or sibling class.' },
  { label: 'int', kind: 'Class', signature: 'int(x=0, base=10)', doc: 'Convert a number or string to an integer.' },
  { label: 'float', kind: 'Class', signature: 'float(x=0.0)', doc: 'Convert a string or number to a floating point number.' },
  { label: 'str', kind: 'Class', signature: 'str(object="")', doc: 'Create a new string object from the given object.' },
  { label: 'bool', kind: 'Class', signature: 'bool(x=False)', doc: 'Return a Boolean value, i.e. one of True or False.' },
  { label: 'list', kind: 'Class', signature: 'list(iterable=())', doc: 'Built-in mutable sequence.' },
  { label: 'dict', kind: 'Class', signature: 'dict(**kwargs)', doc: 'Built-in associative dictionary.' },
  { label: 'set', kind: 'Class', signature: 'set(iterable=())', doc: 'Built-in mutable unordered collection of unique elements.' },
  { label: 'tuple', kind: 'Class', signature: 'tuple(iterable=())', doc: 'Built-in immutable sequence.' },
  { label: 'bytes', kind: 'Class', doc: 'Return a new "bytes" object.' },
  // Built-in Exceptions
  { label: 'Exception', kind: 'Class', doc: 'Common base class for all non-exit exceptions.' },
  { label: 'ValueError', kind: 'Class', doc: 'Inappropriate argument value (of correct type).' },
  { label: 'TypeError', kind: 'Class', doc: 'Inappropriate argument type.' },
  { label: 'KeyError', kind: 'Class', doc: 'Mapping key not found.' },
  { label: 'IndexError', kind: 'Class', doc: 'Sequence index out of range.' },
  { label: 'AttributeError', kind: 'Class', doc: 'Attribute not found.' },
  { label: 'RuntimeError', kind: 'Class', doc: 'Unspecified run-time error.' },
  { label: 'FileNotFoundError', kind: 'Class', doc: 'File or directory not found.' },
  { label: 'ZeroDivisionError', kind: 'Class', doc: 'Second argument to division or modulo operation was zero.' },
  { label: 'StopIteration', kind: 'Class', doc: 'Signal the end from iterator.__next__().' },
  { label: 'NotImplementedError', kind: 'Class', doc: 'Method or function hasn\'t been implemented yet.' },
  { label: 'AssertionError', kind: 'Class', doc: 'Assertion failed.' },
  { label: 'ImportError', kind: 'Class', doc: 'Import can\'t find module, or can\'t find name in module.' }
];

export const PY_KEYWORDS = [
  'def', 'class', 'if', 'elif', 'else', 'for', 'while', 'break', 'continue',
  'return', 'yield', 'try', 'except', 'finally', 'raise', 'with', 'as',
  'import', 'from', 'pass', 'lambda', 'async', 'await', 'global', 'nonlocal',
  'assert', 'del', 'in', 'is', 'not', 'and', 'or'
];

export const PY_SNIPPETS = [];

export const PY_SIGNATURES = (() => {
  const map = {};
  for (const b of PY_BUILTINS) {
    if (b.signature) {
      map[b.label] = { signature: b.signature, doc: b.doc };
    }
  }
  for (const [mod, items] of Object.entries(PY_MEMBERS)) {
    for (const item of items) {
      if (item.signature) {
        map[`${mod}.${item.label}`] = { signature: item.signature, doc: item.doc };
        if (!map[item.label]) {
          map[item.label] = { signature: item.signature, doc: item.doc };
        }
      }
    }
  }
  return map;
})();
