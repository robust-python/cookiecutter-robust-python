use pyo3::prelude::*;

#[pyfunction]
fn sum_as_string(a: usize, b: usize) -> String {
    {{cookiecutter.rust_package_name}}::sum_as_string(a, b)
}

#[pymodule]
fn {{cookiecutter.package_name}}(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(sum_as_string, module)?)?;
    Ok(())
}
